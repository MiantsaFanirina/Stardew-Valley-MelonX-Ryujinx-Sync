# Direct internet networking

StardewSync serves the API from this Windows PC. It does not configure a
router, obtain an ISP public address, or provide a relay. Remote access is not
working until it has been tested from a genuinely external network.

## Requirements

- A public IPv4 address with inbound connections allowed, or a publicly
  reachable IPv6 address.
- A DNS name resolving to the PC's current public address.
- A router/firewall rule forwarding HTTPS to the PC.
- A trusted TLS certificate for that DNS name.

The installer uses TCP 8443 for HTTPS by default and TCP 80 for the
Let's Encrypt HTTP-01 certificate challenge. Reserve the PC's LAN address in
the router before creating port-forward rules. Forward only the required TCP
ports to that address. The Windows installer also adds inbound firewall rules;
use `-SkipFirewall` if you will configure Windows Firewall separately.

## Check whether direct inbound access is possible

1. Find the router's WAN/Internet address in its administration page.
2. Compare it privately with the public IPv4 address reported by a reputable
   address-check service. Do not paste either address into public logs or
   support requests.
3. If they differ, or the WAN address is in `100.64.0.0/10`,
   `10.0.0.0/8`, `172.16.0.0/12`, or `192.168.0.0/16`, the router is behind
   another NAT layer. Ask the ISP whether it can provide a publicly reachable
   IPv4 address and allow inbound connections. Port forwarding on the home
   router alone cannot bypass CGNAT.
4. If the addresses match, configure router port forwarding for TCP 8443 to
   this PC. Forward TCP 80 as well while issuing or renewing the certificate.
   Router interfaces differ; use the router manufacturer's instructions.
5. If using IPv6 instead, confirm the PC has a globally routable IPv6 address
   and add a router IPv6 firewall allow rule for the required port. The
   installer defaults to an IPv4 listener; IPv6 listener configuration has
   not been tested by this project.

If direct inbound connectivity is unavailable, the stated no-relay
architecture cannot provide remote synchronization. Do not substitute a
tunnel, VPN, proxy, VPS, or relay.

## DNS and TLS

Use a DNS name that points directly to your public address. If the address
changes, configure a dynamic-DNS updater on your router or PC and make sure
your certificate name follows that DNS name. A hostname that embeds an old
address is not dynamic DNS.

Install with an administrator PowerShell session, for example:

```powershell
.\scripts\install.ps1 -Domain sync.example.net -Email you@example.net
```

The domain must already resolve to this PC's public IPv4 address, and TCP 80
must be reachable for the HTTP-01 challenge. If certificate issuance fails,
the installer falls back to a self-signed certificate. That is suitable only
for local testing; browsers and Shortcuts will not trust it by default.
Do not expose an internet-facing service with a self-signed certificate.

The dashboard is intended for the PC itself. Device API requests require a
paired bearer token. Keep the token private, revoke a device if it is lost,
and do not share the pairing code or server configuration.

## Verify remote reachability

After installation, check `https://<your-name>:8443/health` from a device
using mobile data (Wi-Fi disabled). A successful check confirms only HTTPS
reachability, not file synchronization. Verify the API upload/download hashes
with a test save before relying on it. Do not count a LAN or localhost check as
an external-network test.

This workspace has not been installed as a Windows startup task, and external
inbound connectivity has not been tested. Router forwarding, ISP public-IP
availability, and mobile-data verification remain user-side steps.
