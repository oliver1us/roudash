package k8s

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"

	apierrors "k8s.io/apimachinery/pkg/api/errors"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/util/validation"
	"k8s.io/apimachinery/pkg/version"
	"k8s.io/client-go/rest"
)

const gatewayGroup = "gateway.networking.k8s.io"

var gatewayKinds = map[string]string{
	"httproutes": "HTTPRoute", "tcproutes": "TCPRoute", "grpcroutes": "GRPCRoute",
	"tlsroutes": "TLSRoute", "udproutes": "UDPRoute", "gateways": "Gateway",
	"gatewayclasses": "GatewayClass", "referencegrants": "ReferenceGrant",
}

type Routing struct {
	Ingresses  []Ingress        `json:"data"`
	Resources  []map[string]any `json:"gatewayResources"`
	RouteKinds []string         `json:"routeKinds"`
	Warnings   []string         `json:"warnings"`
}

func gatewayGet(ctx context.Context, client rest.Interface, target any, path ...string) error {
	data, err := client.Get().AbsPath(append([]string{"/apis", gatewayGroup}, path...)...).
		SetHeader("Accept", "application/json").DoRaw(ctx)
	if err != nil {
		return err
	}
	return json.Unmarshal(data, target)
}

// One served version per resource. A preferred group version alone misses
// experimental routes (e.g. TCPRoute v1alpha2 alongside HTTPRoute v1).
func discoverGateway(ctx context.Context, client rest.Interface) (map[string]string, []string) {
	found := make(map[string]string)
	var group metav1.APIGroup
	if err := gatewayGet(ctx, client, &group); err != nil {
		if apierrors.IsNotFound(err) {
			return found, nil
		}
		return found, []string{"Gateway API discovery: " + err.Error()}
	}
	var warnings []string
	sort.SliceStable(group.Versions, func(i, j int) bool {
		return version.CompareKubeAwareVersionStrings(group.Versions[i].Version, group.Versions[j].Version) > 0
	})
	for _, gv := range group.Versions {
		v := gv.Version
		if len(validation.IsDNS1035Label(v)) != 0 {
			continue
		}
		var resources metav1.APIResourceList
		if err := gatewayGet(ctx, client, &resources, v); err != nil {
			warnings = append(warnings, "Gateway API "+v+": "+err.Error())
			continue
		}
		for _, r := range resources.APIResources {
			if kind, ok := gatewayKinds[r.Name]; ok && kind == r.Kind && found[r.Name] == "" {
				found[r.Name] = v
			}
		}
	}
	return found, warnings
}

func (m *Manager) ListRouting(ctx context.Context) (Routing, error) {
	// Pin all requests in this refresh to the same context.
	m.mu.RLock()
	client := m.client
	m.mu.RUnlock()
	out := Routing{Ingresses: []Ingress{}, Resources: []map[string]any{}}
	if client == nil {
		return out, errors.New("no active Kubernetes connection — please upload a kubeconfig")
	}
	ctx, cancel := context.WithTimeout(ctx, 22*time.Second)
	defer cancel()
	var wg sync.WaitGroup
	var ingressErr error
	wg.Go(func() {
		list, err := client.Ingresses(metav1.NamespaceAll).List(ctx, metav1.ListOptions{})
		ingressErr = err
		if err == nil {
			out.Ingresses = mapIngresses(list.Items)
		}
	})
	versions, warnings := discoverGateway(ctx, client.RESTClient())
	out.Warnings = warnings
	// Each worker owns a result slot; merge in stable order after all reads.
	names := slices.Sorted(maps.Keys(versions))
	lists := make([]struct {
		Items []map[string]any `json:"items"`
		err   error
	}, len(names))
	for i, resource := range names {
		wg.Go(func() {
			lists[i].err = gatewayGet(ctx, client.RESTClient(), &lists[i], versions[resource], resource)
		})
	}
	wg.Wait()
	for i, resource := range names {
		kind := gatewayKinds[resource]
		if err := lists[i].err; err != nil {
			out.Warnings = append(out.Warnings, kind+": "+err.Error())
			continue
		}
		if strings.HasSuffix(kind, "Route") {
			out.RouteKinds = append(out.RouteKinds, kind)
		}
		for _, item := range lists[i].Items {
			if item == nil {
				continue
			}
			item["kind"], item["apiVersion"] = kind, gatewayGroup+"/"+versions[resource]
			out.Resources = append(out.Resources, item)
		}
	}
	if ingressErr != nil {
		out.Warnings = append(out.Warnings, "Ingress: "+ingressErr.Error())
		if len(out.RouteKinds) == 0 {
			return out, fmt.Errorf("cannot list routes: %s", strings.Join(out.Warnings, "; "))
		}
	} else {
		out.RouteKinds = append(out.RouteKinds, "Ingress")
	}
	sort.Strings(out.RouteKinds)
	sort.Strings(out.Warnings)
	return out, nil
}
