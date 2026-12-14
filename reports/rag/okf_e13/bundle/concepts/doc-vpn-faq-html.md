---
type: VPN Support Knowledge
title: VPN Quick Reference (HTML)
description: SYNTHETIC DEMO CONTENT. This quick reference is fictional Acme Corp training
  material and contains no real employee data.
resource: corpus/faq/vpn-faq.html
tags:
- faq
- quick-reference
- troubleshooting
generated:
  by: process:nexus-okf-exporter
  at: '2026-12-13T12:14:14+00:00'
sources:
- id: doc-vpn-faq-html
  title: VPN Quick Reference (HTML)
  resource: corpus/faq/vpn-faq.html
x-nexus-tenant-id: demo
x-nexus-acl-tags:
- employee
x-nexus-document-id: doc-vpn-faq-html
x-nexus-version: '1.0'
x-nexus-owner: IT Support
x-nexus-source: corpus/faq/vpn-faq.html
x-nexus-source-type: html
x-nexus-checksum: 5f4e3f123bf8789916865b097548cd5f65595d95e19006835bb9347b705b9f84
x-nexus-synthetic: true
x-nexus-language: en
x-nexus-metadata-schema-version: 1
---

# VPN Quick Reference (HTML)

## VPN Quick Reference

SYNTHETIC DEMO CONTENT. This quick reference is fictional Acme Corp
training material and contains no real employee data.

## VPN Quick Reference > Common errors

Error 691 usually means the username, password, or VPN access state is
wrong. Check the username, reset the password through the standard
account portal, and try again. If the password works elsewhere, ask IT
to check whether the VPN account is inactive.
A certificate error means the client profile is missing, expired, or
tied to another device. Renew the profile in the Company Portal and
reinstall it. Do not copy a certificate from another device.

## VPN Quick Reference > Reconnect checklist

Disconnect the client and wait five seconds.
Confirm that the Acme gateway is selected.
Reconnect and test one internal site.
Restart the client if the tunnel is still stale.

## VPN Quick Reference > Split tunnel and DNS

Company traffic and internal DNS use the tunnel; public websites use the
local connection. If an internal site does not load while public sites
work, reconnect to refresh routes and DNS. Report the hostname and exact
error if the problem continues.

## VPN Quick Reference > Escalation

Open a ticket with the device name, operating system, client version,
exact error text, and timestamps. Never include passwords, MFA codes,
private keys, or passphrases.

# Citations

[1] corpus/faq/vpn-faq.html
