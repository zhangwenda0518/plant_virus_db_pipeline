# Vendored page-agent (IIFE bundle)

- Upstream: https://github.com/alibaba/page-agent
- Version: 1.12.4 (npm package `page-agent`, MIT)
- File: `page-agent.js` copied unmodified from
  `https://registry.npmmirror.com/page-agent/1.12.4/files/dist/iife/page-agent.demo.js`
- SHA-256: `72f3705cfe3e30fec6b1eae4632eeb7bcc445a817f7a42a2ae1702aec12d0892`
- Bytes: 228364
- Important: the IIFE demo bundle is loaded with `?autoInit=false` by
  `docs/lib/page-copilot.js`; it only exposes `window.PageAgent` and never
  contacts the upstream demo endpoint. All LLM requests go through the local
  `/api/agent/ui-copilot/chat/completions` proxy.
- The bundle contains the upstream demo string/endpoint; it is not used and no
  API key is embedded. The MIT license is in `LICENSE` next to this file.
