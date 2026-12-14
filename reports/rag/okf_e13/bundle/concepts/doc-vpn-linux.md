---
type: VPN Support Knowledge
title: VPN Client Setup — Linux
description: '> SYNTHETIC DEMO CONTENT. This runbook is fictional Acme Corp training
  material. > It does not contain real employee data.'
resource: corpus/runbooks/vpn-linux-setup.md
tags:
- setup
- linux
- certificates
generated:
  by: process:nexus-okf-exporter
  at: '2026-12-13T12:14:14+00:00'
sources:
- id: doc-vpn-linux
  title: VPN Client Setup — Linux
  resource: corpus/runbooks/vpn-linux-setup.md
x-nexus-tenant-id: demo
x-nexus-acl-tags:
- employee
x-nexus-document-id: doc-vpn-linux
x-nexus-version: '1.0'
x-nexus-owner: IT Support
x-nexus-source: corpus/runbooks/vpn-linux-setup.md
x-nexus-source-type: markdown
x-nexus-checksum: fb51d7ea5e00ca034e1a892b324471a862c6c38229ce1dd09e5daa04cfa4c074
x-nexus-synthetic: true
x-nexus-language: en
x-nexus-metadata-schema-version: 1
---

# VPN Client Setup — Linux

## VPN Client Setup — Linux

> SYNTHETIC DEMO CONTENT. This runbook is fictional Acme Corp training material.
> It does not contain real employee data.

## VPN Client Setup — Linux > Before you begin

The Linux client is supported on Ubuntu 22.04 LTS and later, and on the current
Rocky Linux release used by Engineering. You need sudo access and a client
certificate issued through the Company Portal.

## VPN Client Setup — Linux > Installing from the package repository

1. Add the Acme package repository using the instructions in the Company Portal.
2. Install the `acme-vpn` package with your distribution package manager.
3. Confirm the service is installed with `acme-vpn --version`.
4. Import the client profile from the Company Portal.
5. Start the service with `sudo systemctl enable --now acme-vpn`.

Do not install packages from an unknown mirror. If the repository signature
cannot be verified, stop and contact IT Security.

## VPN Client Setup — Linux > Certificates and profiles

The client certificate is tied to your device. Import the PKCS #12 profile with
`acme-vpn profile import` and protect it with a passphrase. Store the passphrase
in the approved password manager, not in a shell history or repository.

If the certificate expires, request a renewal in the Company Portal. The old
certificate remains valid until its expiry date, but the new profile should be
imported before the renewal window closes.

## VPN Client Setup — Linux > Connecting from the command line

1. Run `acme-vpn connect --gateway acme`.
2. Enter your Acme credentials and approve the MFA prompt.
3. Check the status with `acme-vpn status`.
4. Test an internal hostname with `curl` or `ssh`.

For headless servers, use the certificate profile and a service account approved
by the platform team. Interactive MFA is not available on headless hosts.

## VPN Client Setup — Linux > Troubleshooting

- **Service fails to start:** inspect `journalctl -u acme-vpn` for certificate or
route errors.
- **Tunnel connects but DNS fails:** confirm that the profile enables the
internal resolver and restart the service.
- **Certificate import fails:** verify the file is a PKCS #12 profile and that
the passphrase is correct.
- **No route to internal host:** check `ip route` for the tunnel interface and
confirm the hostname resolves to an internal address.

## VPN Client Setup — Linux > When to contact support

Open a ticket with the distribution and kernel version, the client version, the
exact command, and the relevant log lines. Do not attach a private key or
passphrase to the ticket.

# Citations

[1] corpus/runbooks/vpn-linux-setup.md
