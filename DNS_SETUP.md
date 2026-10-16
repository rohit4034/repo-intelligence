# Repo Intelligence DNS setup

Checked on 15 October 2026.

## Confirmed targets

- Domain: `shiptek.space`.
- DNS provider: Spaceship (`launch1.spaceship.net`, `launch2.spaceship.net`).
- Frontend: existing Vercel project `web`; `repo-intelligence.shiptek.space` has been attached.
- Backend server public IP: `92.4.95.219`.

Add these records in Spaceship DNS, using the default TTL:

| Type | Host | Value |
| --- | --- | --- |
| CNAME | repo-intelligence | 5ac2f5b430523e31.vercel-dns-017.com |
| A | api | 92.4.95.219 |

The user added the frontend CNAME. Public DNS now resolves it to the expected
Vercel target, and Vercel reports `misconfigured: false` and `configuredBy: CNAME`.
HTTPS is verified: the frontend returns HTTP 200, and HTTP redirects to HTTPS.
`api.shiptek.space` resolves to `92.4.95.219`; HTTPS health returns 200.
No DNS writes have been made by this agent.

## Deployment checkpoint

- Both DNS records resolve correctly.
- Frontend HTTPS returns 200.
- Backend moved to Docker host interface `172.18.0.1:8100`.
- Dokploy Traefik provides API routing, HTTP redirect, and a trusted TLS certificate.
- Backend HTTPS health returns 200.
- Vercel backend URL updated; frontend proxy health returns 200.
- Existing access keys retained.
