package k8s

import (
	"fmt"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"testing"
)

func TestListRoutingWithPartialAccess(t *testing.T) {
	const base = "/apis/gateway.networking.k8s.io"
	api := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		switch r.URL.Path {
		case "/apis/networking.k8s.io/v1/ingresses", base + "/v1/gateways":
			w.WriteHeader(http.StatusForbidden)
			fmt.Fprint(w, `{"kind":"Status","apiVersion":"v1","status":"Failure","reason":"Forbidden","code":403,"message":"restricted"}`)
		case base:
			fmt.Fprint(w, `{"versions":[{"version":"v1alpha2"},{"version":"v1"},{"version":"v1alpha3"}]}`)
		case base + "/v1":
			fmt.Fprint(w, `{"resources":[{"name":"gateways","kind":"Gateway"},{"name":"httproutes","kind":"HTTPRoute"},{"name":"httproutes/status","kind":"HTTPRoute"}]}`)
		case base + "/v1alpha2":
			fmt.Fprint(w, `{"resources":[{"name":"httproutes","kind":"HTTPRoute"},{"name":"tcproutes","kind":"TCPRoute"}]}`)
		case base + "/v1alpha3":
			fmt.Fprint(w, `{"resources":[{"name":"tlsroutes","kind":"TLSRoute"}]}`)
		case base + "/v1/httproutes", base + "/v1alpha2/tcproutes":
			fmt.Fprint(w, `{"items":[{"metadata":{"namespace":"app","name":"shared"},"spec":{"rules":[]}}]}`)
		case base + "/v1alpha3/tlsroutes":
			fmt.Fprint(w, `{"items":[]}`)
		default:
			t.Errorf("unexpected path %s", r.URL.Path)
			http.NotFound(w, r)
		}
	}))
	defer api.Close()
	manager := NewManager()
	config := fmt.Sprintf(`apiVersion: v1
kind: Config
clusters: [{name: test, cluster: {server: %q}}]
contexts: [{name: test, context: {cluster: test}}]
current-context: test`, api.URL)
	if err := manager.LoadFromBytes("test", []byte(config)); err != nil {
		t.Fatal(err)
	}
	got, err := manager.ListRouting(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	if !slices.Equal(got.RouteKinds, []string{"HTTPRoute", "TCPRoute", "TLSRoute"}) ||
		len(got.Resources) != 2 || got.Resources[0]["apiVersion"] != gatewayGroup+"/v1" ||
		got.Resources[1]["apiVersion"] != gatewayGroup+"/v1alpha2" || got.Resources[1]["kind"] != "TCPRoute" {
		t.Fatalf("unexpected routes: %+v", got)
	}
	if len(got.Warnings) != 2 || !strings.HasPrefix(got.Warnings[0], "Gateway:") ||
		!strings.HasPrefix(got.Warnings[1], "Ingress:") {
		t.Fatalf("expected individual permission errors: %v", got.Warnings)
	}
}
