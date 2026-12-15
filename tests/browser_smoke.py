"""Browser regression test. Run against a fresh, local RouDash test instance."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


def gateway_fixture():
    group = "/apis/gateway.networking.k8s.io"
    proxy = {"namespace": "kong", "name": "kong", "sectionName": "proxy"}
    backend = {"name": "accounts", "port": 3000}
    metadata = {"name": "east", "namespace": "apps"}
    filters = [{"type": "URLRewrite", "urlRewrite": {"path": {
        "type": "ReplacePrefixMatch", "replacePrefixMatch": "/v1/accounts"}}}]
    filters += [{"type": "ExtensionRef", "extensionRef": {
        "group": "configuration.konghq.com", "kind": "KongPlugin", "name": name}}
        for name in ("auth", "size-limit")]
    http = {"metadata": metadata, "spec": {
        "hostnames": ["api.example.test", "internal.example.test"], "parentRefs": [proxy],
        "rules": [{"matches": [{"path": {"type": "PathPrefix", "value": "/openapi/v1/accounts"}}],
                   "filters": filters, "backendRefs": [backend]}]},
        "status": {"parents": [{"parentRef": proxy, "conditions": [
            {"type": t, "status": "True"} for t in ("Accepted", "ResolvedRefs", "Programmed")]}]}}
    tcp = {"metadata": metadata, "spec": {"parentRefs": [dict(proxy, sectionName="stream")],
           "rules": [{"backendRefs": [dict(backend, namespace="data")]}]}}
    gateway = {"metadata": {"namespace": "kong", "name": "kong"},
               "spec": {"gatewayClassName": "kong", "listeners": [
                   {"name": "proxy", "port": 80, "protocol": "HTTP"},
                   {"name": "stream", "port": 9000, "protocol": "TCP"}]},
               "status": {"addresses": [{"value": "172.24.0.60"}]}}
    return {
        group: {"versions": [{"version": "v1alpha2"}, {"version": "v1"}]},
        group + "/v1": {"resources": [{"name": k.lower() + "s", "kind": k}
                                      for k in ("HTTPRoute", "Gateway", "GRPCRoute")] +
                                     [{"name": "gatewayclasses", "kind": "GatewayClass"}]},
        group + "/v1alpha2": {"resources": [{"name": "tcproutes", "kind": "TCPRoute"},
                                           {"name": "httproutes", "kind": "HTTPRoute"}]},
        group + "/v1/httproutes": {"items": [http]},
        group + "/v1/gateways": {"items": [gateway]},
        group + "/v1/gatewayclasses": {"items": [{"metadata": {"name": "kong"},
            "spec": {"controllerName": "konghq.com/kic-gateway-controller"}}]},
        group + "/v1/grpcroutes": {"items": []},
        group + "/v1alpha2/tcproutes": {"items": [tcp]},
    }


class Kube(BaseHTTPRequestHandler):
    def do_GET(self):
        srv = self.server
        path = urlsplit(self.path).path
        if path in srv.gateway:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(srv.gateway[path]).encode())
            return
        if path == "/api/v1/namespaces/apps":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"apiVersion":"v1","kind":"Namespace","metadata":{"name":"apps"}}')
            return
        if path != "/apis/networking.k8s.io/v1/ingresses":
            self.send_error(404)
            return
        srv.requests += 1
        srv.started.set()
        srv.release.wait(10)
        name = srv.name
        route = {"path": "/", "pathType": "Prefix", "backend": {"service": {
            "name": "backend", "port": {"number": 8080}}}}
        item = {"metadata": {"name": name, "namespace": "apps",
                             "annotations": {"konghq.com/plugins": "cors"}},
                "spec": {"tls": [{"hosts": ["web.example.test"], "secretName": "web-tls"}],
                         "rules": [{"host": "web.example.test",
                                    "http": {"paths": [route, dict(route, path="/api")]}}]}}
        body = {"kind": "IngressList", "apiVersion": "networking.k8s.io/v1", "items": [item]}
        if name == "west":
            body["items"].append({
                "metadata": {"name": "reports", "namespace": "ops",
                             "annotations": {"konghq.com/plugins": "metrics"}},
                "spec": {"rules": [{"host": "reports.example.test", "http": {"paths": [route]}}]}
            })
        self.send_response(503 if srv.failed else 200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        try:
            self.wfile.write(json.dumps(body).encode())
        except (ConnectionResetError, BrokenPipeError):
            pass

    def log_message(self, *args):
        pass


def fixture(name):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Kube)
    srv.name, srv.requests, srv.failed = name, 0, False
    srv.gateway = {}
    srv.started, srv.release = threading.Event(), threading.Event()
    srv.release.set()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def run(url, servers):
    a, b = servers
    config = {"apiVersion": "v1", "kind": "Config", "current-context": a.name,
              "users": [{"name": "fixture", "user": {}}],
              "clusters": [{"name": s.name, "cluster": {"server": "http://127.0.0.1:%d" % s.server_port}} for s in servers],
              "contexts": [{"name": s.name, "context": {"cluster": s.name, "user": "fixture"}} for s in servers]}
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        errors, external, docs = [], [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        def local_only(route):
            if urlsplit(route.request.url).netloc != urlsplit(url).netloc:
                external.append(route.request.url)
                route.abort()
            else:
                if route.request.is_navigation_request():
                    docs.append(route.request.url)
                route.continue_()
        page.route("**/*", local_only)
        page.goto(url)
        page.locator("#tabIncluster").click()
        expect(page.locator("#panelIncluster")).to_be_visible()
        page.locator("#tabUpload").click()
        page.locator("#fileInput").set_input_files({"name": "smoke.json", "mimeType": "application/json",
                                                  "buffer": json.dumps(config).encode()})
        page.locator("#uploadBtn").click()
        page.locator(".context-item").filter(has_text=a.name).click()
        page.locator("#activateBtn").click()
        total = page.locator("#statTotal")
        expect(total).to_have_text("2")
        apps = page.locator("#folderNamespaces").get_by_role("checkbox", name="apps")
        ops = page.locator("#folderNamespaces").get_by_role("checkbox", name="ops")
        host = page.get_by_role("checkbox", name="web.example.test")
        plugin = page.get_by_role("checkbox", name="metrics")
        apps.check()
        expect(page.locator(".ingress-name")).to_have_text(a.name)
        ops.check()
        expect(total).to_have_text("2")
        host.check()
        plugin.check()
        expect(total).to_have_text("0")
        page.get_by_role("button", name="Remove host: web.example.test").click()
        expect(host).not_to_be_checked()
        expect(page.locator(".ingress-name")).to_have_text("reports")
        page.locator("#searchInput").fill("missing")
        expect(total).to_have_text("0")
        page.get_by_role("button", name="Clear all").click()
        expect(total).to_have_text("2")
        expect(page.locator("#searchInput")).to_have_value("")
        expect(plugin).not_to_be_checked()
        expect(ops).not_to_be_checked()
        apps.check()
        expect(page.locator("#viewGraph")).to_be_hidden()
        # Observe the renderer through its public API, then interact with the
        # actual canvas. No test-only graph handles in the production app.
        page.evaluate("""() => {vis.Network = new Proxy(vis.Network, {
            construct(target,args) { return window.testNetwork = Reflect.construct(target,args) }
        })}""")
        page.locator("#btnGraph").click()
        expect(page.locator("#graphCanvas canvas")).to_be_visible()
        count = page.locator("#graphCount")
        expect(count).to_have_text("6 nodes · 5 links")
        page.locator("#graphDensity").click()
        expect(count).to_have_text("3 nodes · 2 links")
        page.locator("#graphDensity").click()
        expect(page.get_by_role("button", name="Remove namespace: apps")).to_be_visible()
        page.get_by_role("button", name="Inspect namespace: apps").click()
        expect(page.locator("#viewGraph")).to_be_visible()
        manifest = page.locator(".manifest-section code")
        expect(manifest).to_contain_text("kind: Namespace")
        page.locator(".close-btn").click()
        page.locator("#searchInput").fill("missing")
        expect(page.locator("#graphEmpty")).to_be_visible()
        page.locator("#searchInput").fill("web.example")
        expect(count).to_have_text("6 nodes · 5 links")
        page.evaluate("""() => new Promise(resolve => {
            testNetwork.once('stabilized', () => resolve(true));
            testNetwork.stabilize(200);
        })""")
        page.locator("button", has_text="Fit view").click()
        point = page.evaluate("""testNetwork.canvasToDOM(testNetwork.getPosition('ingress:apps/west'))""")
        page.locator("#graphCanvas canvas").click(position=point)
        expect(page.locator("#panelTitle")).to_contain_text("Ingress Spec")
        expect(manifest).to_contain_text("secretName: web-tls")
        yaml_object = manifest.evaluate("(code) => jsyaml.load(code.textContent)")
        assert len(yaml_object["spec"]["rules"][0]["http"]["paths"]) == 2
        page.get_by_role("button", name="JSON", exact=True).click()
        assert json.loads(manifest.inner_text()) == yaml_object
        page.locator(".detail-plugin-badge").click()
        expect(page.locator(".manifest-note")).to_contain_text("Showing the related Ingress")
        expect(manifest).to_contain_text("kind: Ingress")
        expect(page.get_by_role("button", name="YAML", exact=True)).to_have_attribute("aria-pressed", "true")
        page.locator("#panelBackBtn").click()
        expect(manifest).to_contain_text("secretName: web-tls")
        page.locator(".close-btn").click()
        page.evaluate("""() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))""")
        page.evaluate("""testNetwork.moveTo({scale:1.47, position:{x:18,y:35}})""")
        scale = page.evaluate("testNetwork.getScale()")

        # Change only the browser's cached route to simulate a tab waking up
        # after multiple rotation intervals. Exercise the real 401 + HEAD path.
        page.evaluate("ROUTES_MAP.ingresses = '/expired-test-route'")
        with page.expect_request(lambda r: r.method == "HEAD" and r.url == url + "/"):
            page.locator("#refreshBtn").click()
        expect(page.locator("#lastRefresh")).to_contain_text("Updated")
        expect(page.locator("#searchInput")).to_have_value("web.example")
        expect(apps).to_be_checked()
        actual = page.evaluate("testNetwork.getScale()")
        assert abs(actual - scale) < .001, (scale, actual)
        assert len(docs) == 1
        a.failed = True
        page.locator("#refreshBtn").click()
        expect(page.locator("#syncError")).to_contain_text("Showing data from")
        expect(count).to_have_text("6 nodes · 5 links")
        a.failed = False
        a.release.clear()
        a.started.clear()
        before = a.requests
        page.locator("#refreshBtn").click()
        assert a.started.wait(3)
        page.evaluate("void fetchIngresses()")
        assert a.requests == before + 1
        page.locator("#contextSwitcher").select_option("smoke:" + b.name)
        expect(page.locator("#breadcrumbCluster")).to_have_text(b.name)
        expect(page.locator("#syncError")).to_be_hidden()
        a.release.set()
        expect(page.locator("#lastRefresh")).to_contain_text("Updated")
        expect(apps).not_to_be_checked()
        expect(page.locator("#noFilters")).to_be_visible()
        # Use the real refresh timer, advancing the browser clock only.
        page.clock.install()
        page.locator("#autoRefreshCheck").check()
        before = b.requests
        page_route = page.evaluate("API.ingresses")
        with page.expect_response(lambda r: r.request.method == "GET" and r.url.endswith(page_route)):
            page.clock.fast_forward(30000)
        assert b.requests == before + 1
        page.locator("#autoRefreshCheck").uncheck()
        page.set_viewport_size({"width": 390, "height": 844})
        page.locator(".sidebar-toggle").click()
        page.locator("#btnDashboard").click()
        expect(page.locator(".ingress-name")).to_have_text(b.name)
        page.locator(".ingress-card").click()
        expect(page.locator("#panelTitle")).to_contain_text("Ingress Spec")
        expect(manifest).to_contain_text(f"name: {b.name}")
        page.locator(".close-btn").click()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.set_viewport_size({"width": 1280, "height": 800})
        b.gateway = gateway_fixture()
        page.locator("#refreshBtn").click()
        expect(total).to_have_text("3")
        expect(page.locator("#syncError")).to_be_hidden()
        page.get_by_role("checkbox", name="kong/kong").check()
        expect(total).to_have_text("2")
        page.get_by_role("checkbox", name="HTTPRoute").check()
        http = page.locator(".ingress-card")
        expect(http).to_contain_text("Programmed: True")
        expect(http).to_contain_text("HTTP:80")
        expect(http.locator(".plugin-badge")).to_have_text(["auth", "size-limit"])
        http.locator(".routes-toggle-bar").click()
        expect(http.locator("tbody tr")).to_have_count(2)
        expect(http.locator("tbody")).to_contain_text("/openapi/v1/accounts → /v1/accounts")
        http.locator(".ingress-name").click()
        expect(manifest).to_contain_text("kind: HTTPRoute")
        page.locator("#refreshBtn").click()
        expect(page.locator("#refreshBtn")).to_be_enabled()
        expect(manifest).to_contain_text("kind: HTTPRoute")
        page.locator(".close-btn").click()
        page.get_by_role("checkbox", name="HTTPRoute").uncheck()
        page.get_by_role("checkbox", name="TCPRoute").check()
        expect(page.locator(".ingress-card")).to_contain_text("TCP:9000")
        expect(page.locator(".ingress-card a")).to_have_count(0)
        page.locator(".ingress-card").click()
        expect(manifest).to_contain_text("gateway.networking.k8s.io/v1alpha2")
        page.locator(".detail-path-card .backend-service").click()
        expect(page.locator(".manifest-note")).to_contain_text("Showing the related TCPRoute")
        page.locator(".close-btn").click()
        page.locator("#btnGraph").click()
        neighbors = page.evaluate("testNetwork.getConnectedNodes('ingress:TCPRoute:apps/east')")
        assert "service:data/accounts" in neighbors and "infrastructure:Gateway:kong/kong" in neighbors
        b.failed = True
        page.locator("#refreshBtn").click()
        expect(page.locator("#syncError")).to_contain_text("Ingress:")
        expect(total).to_have_text("1")
        assert not errors, errors
        assert not external, external
        browser.close()


if __name__ == "__main__":
    servers = [fixture("west"), fixture("east")]
    try:
        run(os.environ["ROUDASH_TEST_URL"].rstrip("/"), servers)
        print("PASS: Gateway API, mixed routing, graph, route renewal, error recovery, context race, autosync, mobile and offline assets")
    finally:
        for server in servers:
            server.release.set()
            server.shutdown()
            server.server_close()
