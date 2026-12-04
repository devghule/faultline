# Security Policy

## Reporting a vulnerability
Please **do not open a public issue**. Report privately via GitHub's
[private vulnerability reporting](https://github.com/devghule/faultline/security/advisories/new).
I aim to respond within 7 days.

## Security model (summary)
- Faultline's investigator is **read-only**. It can query telemetry but cannot change any system.
- Telemetry (log lines, span attributes) is **untrusted input**. It is isolated from instructions in prompts and screened for prompt injection.
- The alert webhook is authenticated with an HMAC signature.
- Secrets are never committed. GitHub secret scanning with push protection is enabled.
- Dependencies are monitored by Dependabot; code is scanned by CodeQL; images are scanned by Trivy.
