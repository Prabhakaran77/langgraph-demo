---
type: VPN Support Knowledge
title: VPN Frequently Asked Questions
description: '> SYNTHETIC DEMO CONTENT. This FAQ is fictional Acme Corp training material.
  > It does not contain real employee data.'
resource: corpus/faq/vpn-faq.md
tags:
- faq
- troubleshooting
- reconnect
- dns
generated:
  by: process:nexus-okf-exporter
  at: '2026-12-13T12:14:14+00:00'
sources:
- id: doc-vpn-faq
  title: VPN Frequently Asked Questions
  resource: corpus/faq/vpn-faq.md
x-nexus-tenant-id: demo
x-nexus-acl-tags:
- employee
x-nexus-document-id: doc-vpn-faq
x-nexus-version: '1.0'
x-nexus-owner: IT Support
x-nexus-source: corpus/faq/vpn-faq.md
x-nexus-source-type: markdown
x-nexus-checksum: 3136da23a902826bc90f477e16414f48d5397a47d84789a1791038374a136c78
x-nexus-synthetic: true
x-nexus-language: en
x-nexus-metadata-schema-version: 1
---

# VPN Frequently Asked Questions

## VPN Frequently Asked Questions

> SYNTHETIC DEMO CONTENT. This FAQ is fictional Acme Corp training material.
> It does not contain real employee data.

## VPN Frequently Asked Questions > Connection and reconnect

**The VPN disconnects after my laptop wakes up. What should I check?**

Windows and macOS can keep a stale tunnel after sleep. Disconnect, wait five
seconds, and reconnect. If the drop repeats, restart the client and open a
ticket with the time of the last disconnect.

**The client says connected but internal sites do not load.**

Disconnect and reconnect to refresh routes. Confirm that the Acme gateway is
selected and that the internal hostname resolves. If only one site fails, report
the site name and the exact error; if all internal sites fail, treat it as a
tunnel or DNS problem.

**Can I use the VPN on a hotel or airport Wi-Fi network?**

Yes, if the network allows outbound TLS. Captive portals must be completed before
you connect. If the client cannot reach the gateway, try a personal hotspot and
open a ticket if the hotspot works.

## VPN Frequently Asked Questions > MFA and sign-in

**The MFA prompt never arrives. What should I do?**

Wait 30 seconds and select Resend once. Confirm that the authenticator app has
network access and that the device time is automatic. After three failed
attempts, stop and contact the IT service desk.

**I changed my phone. How do I approve MFA?**

Re-enroll the authenticator through the account security page before connecting.
If you cannot sign in, the service desk must verify your identity and reset the
MFA enrollment.

**Error 691 keeps appearing.**

Error 691 usually means the username, password, or VPN access state is wrong.
Check the username, reset the password through the standard account portal, and
try again. If the password works elsewhere, ask IT to check whether the VPN
account is inactive.

## VPN Frequently Asked Questions > Split tunnel and DNS

**Which traffic goes through the VPN?**

Acme uses split tunnel. Company traffic and internal DNS go through the tunnel;
public websites use the local connection. This is expected and is not a
misconfiguration.

**An internal site resolves to the wrong address.**

Reconnect first. If the wrong address persists, clear the local DNS cache using
the operating system's standard command and reconnect. Report the hostname and
the address you received; do not edit hosts files unless IT asks you to.

**Can I force all traffic through the VPN?**

No. Full tunnel is an exception approved by IT Security for specific roles. Do
not change the profile or add default routes yourself.

## VPN Frequently Asked Questions > Performance

**The VPN is slow.**

Test the same internal site without the VPN where policy allows, and test a
public speed test with the VPN connected. If only internal sites are slow,
report the site. If everything is slow, note the gateway and time so IT can check
capacity.

**Large downloads fail through the VPN.**

Some internal repositories limit large transfers. Retry once, then open a ticket
with the repository name, file size, and error. Do not disable the VPN to bypass
an internal control.

## VPN Frequently Asked Questions > Common errors

**Certificate error or expired certificate.**

Renew the profile in the Company Portal and reinstall it. Do not copy a
certificate from another device. If the renewal fails, open a ticket and include
the certificate expiry date, not the private key.

**"No preconfigured gateways" or an empty gateway list.**

Sign out and back in to refresh the profile. If the list stays empty, reinstall
the client profile from the Company Portal. If that fails, contact support.

**The client cannot be installed.**

Confirm that you are an administrator on the device and that another VPN client
is not installed. Restart and retry. If the installer still fails, provide the
installer log to support.

## VPN Frequently Asked Questions > Escalation

Open a ticket when you have completed the relevant checks and still cannot
connect, when a certificate cannot be renewed, or when the tunnel drops
repeatedly. Include the device name, operating system, client version, exact
error text, and timestamps. Never include passwords, MFA codes, private keys, or
passphrases in a ticket.

# Citations

[1] corpus/faq/vpn-faq.md
