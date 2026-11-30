const browserOSV = (() => {
  const pypi = /^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$/;
  const npm = /^(?:@[A-Za-z0-9~._-]+\/)?[A-Za-z0-9~._-]+$/;
  const npmVersion = /^v?\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$/;
  const normalize = (name, ecosystem) => ecosystem === "PyPI" ? name.toLowerCase().replace(/[-_.]+/g,"-") : name;

  function manifestPackages({formato,conteudo}) {
    const packages = [], ignorados = [];
    function add(name, version, ecosystem) {
      if (ecosystem === "npm" && version.startsWith("npm:")) {
        const alias = /^npm:((?:@[^/]+\/)?[^@]+)(?:@(.*))?$/.exec(version);
        if (alias) [,name,version=""] = alias;
      }
      if (!(ecosystem === "npm" ? npm : pypi).test(name) || /^(file:|link:|workspace:)/.test(version)) {
        ignorados.push(name);
        return;
      }
      const exact = ecosystem === "npm" ? npmVersion : /^[0-9][0-9A-Za-z.!+_-]*$/;
      packages.push({name, ecosystem, version:exact.test(version) ? version : ""});
    }
    const content = conteudo.replace(/^\uFEFF/,"");
    if (formato === "package.json") {
      let json;
      try { json = JSON.parse(content); }
      catch { throw new Error("O package.json contém JSON inválido."); }
      if (!json || typeof json !== "object" || Array.isArray(json)) throw new Error("Envie um objeto package.json.");
      for (const key of ["dependencies","devDependencies","optionalDependencies","peerDependencies"]) {
        const section = Object.hasOwn(json,key) ? json[key] : {};
        if (!section || typeof section !== "object" || Array.isArray(section) ||
            Object.values(section).some(version => typeof version !== "string")) {
          throw new Error("Seção inválida no package.json: " + key);
        }
        for (const [name,version] of Object.entries(section)) add(name,version.trim(),"npm");
      }
    } else if (formato === "requirements.txt") {
      for (const [index,raw] of content.replace(/\\\r?\n/g," ").split(/\r?\n/).entries()) {
        const line = raw.split(/[;#]/,1)[0].trim();
        if (!line) continue;
        const match = /^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]+\])?\s*(.*)$/.exec(line);
        if (!match || (match[2] && !/^[<>=!~@]/.test(match[2]))) {
          ignorados.push("Linha " + (index+1));
          continue;
        }
        const version = /^={2,3}\s*([^\s,]+)(?:\s+--hash=.*)?$/.exec(match[2]);
        add(match[1],version?.[1] ?? "","PyPI");
      }
    } else {
      throw new Error("Selecione requirements.txt ou package.json.");
    }
    if (!packages.length) throw new Error("O manifesto não contém dependências reconhecidas.");
    return {packages,ignorados};
  }

  function severity(advisory) {
    for (const field of ["database_specific","ecosystem_specific"]) {
      const level = String(advisory[field]?.severity ?? "").trim().toLowerCase();
      if (level === "medium") return "moderate";
      if (["critical","high","moderate","low"].includes(level)) return level;
    }
    const scores = (advisory.severity ?? []).map(({score})=>{
      if (typeof score !== "string" || !/^CVSS:3\.[01]\//.test(score)) return Number(score);
      const m = Object.fromEntries(score.split("/").slice(1).map(metric=>metric.split(":")));
      const impact = {H:.56,L:.22,N:0};
      const iss = 1 - ["C","I","A"].reduce((product,key)=>product*(1-impact[m[key]]),1);
      const changed = m.S === "C";
      const baseImpact = changed ? 7.52*(iss-.029)-3.25*(iss-.02)**15 : 6.42*iss;
      const exploitability = 8.22*({N:.85,A:.62,L:.55,P:.20}[m.AV])*({L:.77,H:.44}[m.AC])*
        ({N:.85,L:changed ? .68 : .62,H:changed ? .50 : .27}[m.PR])*({N:.85,R:.62}[m.UI]);
      return baseImpact <= 0 ? 0 : Math.ceil(Math.min(10,(baseImpact+exploitability)*(changed?1.08:1))*10-1e-9)/10;
    });
    const score = Math.max(0,...scores.filter(score=>score>0 && score<=10));
    return score>=9 ? "critical" : score>=7 ? "high" : score>=4 ? "moderate" : score>0 ? "low" : "unknown";
  }

  async function queryPackage(pacote, since, signal) {
    const {name,ecosystem,version} = pacote;
    const query = {package:{name,ecosystem}};
    if (version) query.version = version;
    const avisos = new Map(), tokens = new Set();
    for (let page=0; page<100; page++) {
      const response = await fetch("https://api.osv.dev/v1/query",{
        method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(query), signal,
      });
      if (!response.ok) throw new Error("OSV respondeu HTTP " + response.status + ".");
      const data = await response.json();
      if (!data || typeof data!=="object" || Array.isArray(data) ||
          (Object.hasOwn(data,"vulns") && !Array.isArray(data.vulns))) {
        throw new Error("A OSV retornou um lote inválido.");
      }
      for (const entry of data.vulns ?? []) {
        if (!entry || typeof entry.id !== "string" || !entry.id) throw new Error("Aviso OSV inválido.");
        if (entry.withdrawn || avisos.has(entry.id)) continue;
        const fixes = new Set();
        for (const affected of entry.affected ?? []) {
          const pkg = affected.package;
          if (pkg?.ecosystem !== ecosystem || typeof pkg.name !== "string" || normalize(pkg.name,ecosystem) !== normalize(name,ecosystem)) continue;
          for (const range of affected.ranges ?? []) {
            if (!["SEMVER","ECOSYSTEM"].includes(range.type)) continue;
            for (const event of range.events ?? []) if (typeof event.fixed === "string") fixes.add(event.fixed);
          }
        }
        avisos.set(entry.id,{
          aviso:entry.id, cves:[...new Set([entry.id,...(entry.aliases ?? [])])].filter(id=>/^CVE-\d{4}-\d{4,}$/.test(id)),
          resumo:entry.summary, severidade:severity(entry), fonte:"https://osv.dev/vulnerability/"+encodeURIComponent(entry.id),
          publicado_ou_atualizado_na_semana:[entry.modified,entry.published].some(value=>Date.parse(value)>=since),
          versoes_de_correcao_informadas:[...fixes].sort(),
          acao:fixes.size ? "revisar_correcao" : "investigar",
          comando_atualizacao:fixes.size && !name.startsWith("-")
            ? ecosystem === "npm" ? "npm install "+name+"@latest" : "pip install -U "+name : null,
        });
      }
      const token = data.next_page_token;
      if (!token) return {pacote,avisos:[...avisos.values()]};
      if (typeof token !== "string" || tokens.has(token)) throw new Error("A paginação da OSV é inválida.");
      tokens.add(token);
      query.page_token = token;
    }
    throw new Error("A consulta ultrapassou o limite de páginas da OSV.");
  }

  return async function ({pacotes,manifesto}) {
    const {packages,ignorados} = manifesto ? manifestPackages(manifesto) : {packages:pacotes,ignorados:[]};
    const unique = new Map();
    for (const item of packages) {
      const name = item.name.trim(), version = (item.version ?? "").trim();
      const ecosystem = item.ecosystem || (name.startsWith("@") || name.toLowerCase()==="next" ? "npm" : "PyPI");
      if (!(ecosystem === "npm" ? npm : pypi).test(name) || !["npm","PyPI"].includes(ecosystem)) {
        throw new Error("Informe um nome de pacote e um ecossistema válidos.");
      }
      if (version && !(ecosystem === "npm" ? npmVersion : /^[0-9][0-9A-Za-z.!+_-]*$/).test(version)) {
        throw new Error("Informe a versão exata instalada de " + name + ".");
      }
      unique.set(JSON.stringify([ecosystem,normalize(name,ecosystem),version]),{name,version,ecosystem});
    }
    if (!unique.size || unique.size>150) throw new Error("Informe de 1 a 150 dependências únicas.");
    const pool = [...unique.values()];
    const since = Date.now() - 7*86_400_000;
    const stop = new AbortController();
    const signal = AbortSignal.any([stop.signal,AbortSignal.timeout(180000)]);
    const stack = new Array(pool.length);
    let next = 0;
    try {
      await Promise.all(Array.from({length:Math.min(pool.length,6)},async()=>{
        while (next<pool.length) {
          const index = next++;
          stack[index] = await queryPackage(pool[index],since,signal);
        }
      }));
    } catch (error) {
      stop.abort();
      if (error instanceof TypeError) throw new Error("Não foi possível acessar a OSV pelo navegador.");
      throw error;
    }
    return {stack,ignorados,gerado_em:new Date().toISOString()};
  };
})();
