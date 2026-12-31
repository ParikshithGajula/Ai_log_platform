# AI Log Platform frontend

React + Vite + Recharts. From this directory:

```sh
npm ci
npm run dev
npm run lint
npm test
npm run build
```

Configure VITE_API_URL (defaults to http://localhost:8000) and VITE_BASE_PATH (defaults to /) in .env.local. Docker uses a relative /api proxy. GitHub Pages deploy sets the repository-specific base; supply your HTTPS API URL separately. Never include access tokens or provider keys in Vite config.

See the root README for full-stack setup.
