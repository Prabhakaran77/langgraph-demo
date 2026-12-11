# VPN Client Setup — Linux

> SYNTHETIC DEMO CONTENT. This runbook is fictional Acme Corp training material.
> It does not contain real employee data.

## Before you begin

The Linux client is supported on Ubuntu 22.04 LTS and later, and on the current
Rocky Linux release used by Engineering. You need sudo access and a client
certificate issued through the Company Portal.

## Installing from the package repository

1. Add the Acme package repository using the instructions in the Company Portal.
2. Install the `acme-vpn` package with your distribution package manager.
3. Confirm the service is installed with `acme-vpn --version`.
4. Import the client profile from the Company Portal.
5. Start the service with `sudo systemctl enable --now acme-vpn`.

Do not install packages from an unknown mirror. If the repository signature
cannot be verified, stop and contact IT Security.

## Certificates and profiles

The client certificate is tied to your device. Import the PKCS #12 profile with
`acme-vpn profile import` and protect it with a passphrase. Store the passphrase
in the approved password manager, not in a shell history or repository.

If the certificate expires, request a renewal in the Company Portal. The old
certificate remains valid until its expiry date, but the new profile should be
imported before the renewal window closes.

## Connecting from the command line

1. Run `acme-vpn connect --gateway acme`.
2. Enter your Acme credentials and approve the MFA prompt.
3. Check the status with `acme-vpn status`.
4. Test an internal hostname with `curl` or `ssh`.

For headless servers, use the certificate profile and a service account approved
by the platform team. Interactive MFA is not available on headless hosts.

## Troubleshooting

- **Service fails to start:** inspect `journalctl -u acme-vpn` for certificate or
  route errors.
- **Tunnel connects but DNS fails:** confirm that the profile enables the
  internal resolver and restart the service.
- **Certificate import fails:** verify the file is a PKCS #12 profile and that
  the passphrase is correct.
- **No route to internal host:** check `ip route` for the tunnel interface and
  confirm the hostname resolves to an internal address.

## When to contact support

Open a ticket with the distribution and kernel version, the client version, the
exact command, and the relevant log lines. Do not attach a private key or
passphrase to the ticket.
