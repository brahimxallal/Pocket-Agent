# Security reporting

Report suspected vulnerabilities privately to the repository owner through an existing private channel. Include the affected revision, interface, impact and a minimal synthetic or loopback reproduction. Keep credentials, captures, private hostnames and workplace data out of issues and pull requests.

Pocket Agent controllers should run on loopback or an explicitly configured private link. Scope device tokens and provider access to the intended use. Inspect an uncertain input before sending another action. See the [control and privacy contract](docs/computer-use.md) and [remote access guide](docs/remote-access.md) for deployment boundaries.

For suspected credential exposure, revoke or rotate the affected secret and notify the repository owner. A removed file can remain in Git history.
