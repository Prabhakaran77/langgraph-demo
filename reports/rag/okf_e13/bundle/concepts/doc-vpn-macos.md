---
type: VPN Support Knowledge
title: VPN Client Setup — macOS
description: '> SYNTHETIC DEMO CONTENT. This runbook is fictional Acme Corp training
  material. > It does not contain real employee data.'
resource: corpus/runbooks/vpn-macos-setup.md
tags:
- setup
- macos
- keychain
generated:
  by: process:nexus-okf-exporter
  at: '2026-12-13T12:14:14+00:00'
sources:
- id: doc-vpn-macos
  title: VPN Client Setup — macOS
  resource: corpus/runbooks/vpn-macos-setup.md
x-nexus-tenant-id: demo
x-nexus-acl-tags:
- employee
x-nexus-document-id: doc-vpn-macos
x-nexus-version: '1.0'
x-nexus-owner: IT Support
x-nexus-source: corpus/runbooks/vpn-macos-setup.md
x-nexus-source-type: markdown
x-nexus-checksum: cc6fa3641cb351da25c361bb0558047a19bf8f2e822ef33b7c96bcb86ae8105e
x-nexus-synthetic: true
x-nexus-language: en
x-nexus-metadata-schema-version: 1
---

# VPN Client Setup — macOS

## VPN Client Setup — macOS

> SYNTHETIC DEMO CONTENT. This runbook is fictional Acme Corp training material.
> It does not contain real employee data.

## VPN Client Setup — macOS > Before you begin

Confirm that your Mac is running a supported macOS release and that you have an
active Acme account. The client requires administrator approval during install.

## VPN Client Setup — macOS > Installing the client

1. Open the Company Portal and download **Acme VPN for macOS**.
2. Open the package and approve the installer.
3. Allow the system extension when macOS prompts you.
4. Restart the Mac if the installer asks for it.
5. Open the client and confirm that the Acme gateway is listed.

If macOS blocks the extension, open **System Settings → Privacy & Security** and
allow the Acme VPN software, then restart the client.

## VPN Client Setup — macOS > Keychain and certificates

The client stores its certificate in the login keychain. If the client asks for
the keychain password after a macOS upgrade, choose **Always Allow** for the Acme
VPN helper. Do not export the certificate to another device.

If the certificate is missing, reinstall the client profile from the Company
Portal. A manual certificate copy is not supported.

## VPN Client Setup — macOS > Connecting and reconnecting

1. Select the Acme gateway and choose **Connect**.
2. Sign in with your Acme username and password.
3. Approve the MFA prompt.
4. Confirm that the menu-bar icon shows a connected tunnel.

After sleep or a Wi-Fi change, the tunnel may show connected while routes are
stale. Disconnect, wait five seconds, and reconnect. If the menu-bar icon is
stuck, quit the client completely and reopen it.

## VPN Client Setup — macOS > Troubleshooting

- **Keychain prompt loop:** choose Always Allow, then restart the client.
- **DNS failures:** disconnect and reconnect so the client can refresh the
internal resolver configuration.
- **Slow internal sites:** test the same site without the VPN to separate a
server problem from a tunnel problem.
- **Repeated disconnects:** capture the client log from the Help menu and open a
ticket with the timestamp.

## VPN Client Setup — macOS > When to contact support

Contact the IT service desk if the system extension cannot be approved, the
keychain prompt repeats after a restart, or the tunnel drops more than twice in
an hour. Include the macOS version, client version, and the exact error text.

# Citations

[1] corpus/runbooks/vpn-macos-setup.md
