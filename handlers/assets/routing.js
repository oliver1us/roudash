// Keep the Kubernetes objects intact for YAML/JSON inspection. Only routes
// contribute to workspace totals; Gateways, classes and grants are context.
let infrastructure = new Map();
let routeKinds = [];
const gatewayGroup = 'gateway.networking.k8s.io';
const resourceName = m => [m.metadata.namespace, m.metadata.name].filter(Boolean).join('/');
const resourceKey = m => `${m.kind}:${resourceName(m)}`;
const routeId = i => i.kind === 'Ingress' ? `${i.namespace}/${i.name}` : resourceKey(i.manifest);
const serviceId = (i, p) => `${p.serviceNamespace || i.namespace}/${p.serviceName}`;
const html = value => String(value ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&#39;');
const orDefault = (list, fallback) => list?.length ? list : [fallback];

function conditions(list = []) {
    return list.map(c => `${c.type}: ${c.status}${c.status !== 'True' && c.reason ? ` (${c.reason})` : ''}`).join(' · ');
}

function parentInfo(ref, ns) {
    const gateway = (ref.group ?? gatewayGroup) === gatewayGroup && (ref.kind ?? 'Gateway') === 'Gateway';
    const name = `${ref.namespace || ns}/${ref.name}`;
    const key = gateway ? `Gateway:${name}` : '';
    const object = infrastructure.get(key);
    const listeners = (object?.spec.listeners || []).filter(l =>
        (!ref.sectionName || ref.sectionName === l.name) && (!ref.port || ref.port === l.port));
    const label = [gateway ? name : `${ref.kind}: ${name}`, ref.sectionName, ref.port,
        ...listeners.map(l => `${ref.sectionName ? '' : l.name + ' '}${l.protocol}:${l.port}`),
        ...(object?.status?.addresses || []).map(a => a.value)].filter(Boolean).join(' · ');
    return {key, name, label, object, listeners};
}

// Associate grants with the specific Service references they cover. Actual
// acceptance is reported by the controller, not inferred from the grant.
function relatedGrant(i, grant) {
    if (grant.kind !== 'ReferenceGrant' || i.kind === 'Ingress' || grant.metadata.namespace === i.namespace) return false;
    return grant.spec.from.some(f => f.namespace === i.namespace && f.group === gatewayGroup && f.kind === i.kind) &&
        grant.spec.to.some(t => !t.group && t.kind === 'Service' && i.paths.some(p =>
            p.serviceName !== 'N/A' && p.serviceNamespace === grant.metadata.namespace && (!t.name || t.name === p.serviceName)));
}

function mapRoute(manifest) {
    const {kind, metadata, spec, status} = manifest;
    const {name, namespace, annotations, creationTimestamp} = metadata;
    const parents = (spec.parentRefs || []).map(r => parentInfo(r, namespace));
    const health = (status?.parents || []).map(p => {
        const {label} = parentInfo(p.parentRef, namespace);
        return {label, text:conditions(p.conditions)};
    });
    const classes = new Set(parents.map(p => p.object?.spec.gatewayClassName).filter(Boolean));
    const plugins = new Set((annotations?.['konghq.com/plugins'] || '').split(',').map(s => s.trim()).filter(Boolean));
    const paths = [];
    for (const rule of spec.rules || []) {
        const filters = [...(rule.filters || []), ...(rule.backendRefs || []).flatMap(b => b.filters || [])];
        for (const {extensionRef: ref} of filters) {
            if (ref?.group === 'configuration.konghq.com' && ref.kind === 'KongPlugin') plugins.add(ref.name);
        }
        const rewrite = rule.filters?.find(f => f.type === 'URLRewrite')?.urlRewrite?.path;
        for (const host of orDefault(spec.hostnames, kind === 'HTTPRoute' || kind === 'GRPCRoute' ? '*' : '')) {
            for (const match of orDefault(rule.matches, {})) {
                let path = '', pathType = kind.replace(/Route$/, '');
                if (kind === 'HTTPRoute') {
                    path = match.path?.value ?? '/';
                    pathType = match.path?.type || 'PathPrefix';
                } else if (kind === 'GRPCRoute') {
                    path = [match.method?.service, match.method?.method].filter(Boolean).join('/');
                }
                for (const backend of orDefault(rule.backendRefs, {})) {
                    const service = !backend.group && (backend.kind || 'Service') === 'Service';
                    paths.push({host, path, pathType, rewrite:rewrite?.replacePrefixMatch ?? rewrite?.replaceFullPath,
                        rewriteType:rewrite?.type, serviceNamespace:backend.namespace || namespace,
                        serviceName:service && backend.name || 'N/A', servicePort:backend.port ?? '',
                        otherBackend:service ? '' : `${backend.kind}: ${backend.name}`});
                }
            }
        }
    }
    return {kind, manifest, name, namespace, parents, health, paths, plugins:[...plugins],
        ingressClass:[...classes].join(', ') || 'N/A', creationTime:creationTimestamp || ''};
}

function loadRouting(result) {
    routeKinds = result.routeKinds || [];
    infrastructure = new Map();
    const routes = [];
    for (const item of result.gatewayResources || []) {
        if (item.kind.endsWith('Route')) routes.push(item);
        else infrastructure.set(resourceKey(item), item);
    }
    allIngresses = result.data.map(i => ({...i, kind:'Ingress', parents:[], health:[]})).concat(routes.map(mapRoute));
}

function routingSummary(i) {
    if (i.kind === 'Ingress') return '';
    const lines = i.parents.flatMap(p => {
        const reports = i.health.filter(h => h.label === p.label && h.text);
        return reports.length ? reports.map(h => `${p.label} — ${h.text}`) : [p.label];
    });
    return lines.map(line => `<div class="routing-summary">${html(line)}</div>`).join('');
}

function backendLabel(i, p) {
    return p.otherBackend || (p.serviceNamespace && p.serviceNamespace !== i.namespace ? serviceId(i,p) : p.serviceName);
}

function routeURL(i, p) {
    if (!['Ingress','HTTPRoute'].includes(i.kind) || p.pathType === 'RegularExpression') return '';
    const host = p.host === '*' || !p.host ? i.loadBalancer : p.host;
    if (!host || host.includes('*')) return '';
    const listeners = i.parents.flatMap(p => p.listeners);
    const listener = listeners.find(l => ['HTTP','HTTPS'].includes(l.protocol));
    const scheme = listener?.protocol === 'HTTPS' ? 'https' : 'http';
    const port = listener && listener.port !== (scheme === 'https' ? 443 : 80) ? ':' + listener.port : '';
    return `${scheme}://${host}${port}${p.path}`;
}

function showInfrastructure(key) {
    const m = infrastructure.get(key);
    const lines = [conditions(m.status?.conditions), m.spec.controllerName, m.spec.gatewayClassName,
        ...(m.status?.addresses || []).map(a => a.value),
        ...(m.spec.listeners || []).map(l => `${l.name} · ${l.protocol}:${l.port}`)];
    document.getElementById('rightPanel').classList.remove('collapsed');
    document.getElementById('panelTitle').textContent = m.kind;
    document.getElementById('panelContent').innerHTML = `<div class="detail-section">
        <label>${html(resourceName(m))}</label>${lines.filter(Boolean).map(s => `<div class="detail-value">${html(s)}</div>`).join('')}</div>`;
    return allIngresses.filter(i => i.parents.some(p => p.key === key ||
        (m.kind === 'GatewayClass' && p.object?.spec.gatewayClassName === m.metadata.name)));
}
