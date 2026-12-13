---
type: VPN Support Knowledge
title: Synthetic VPN Resolution Notes
description: '> SYNTHETIC DEMO CONTENT. These notes are fictional Acme Corp training
  material. > They do not describe real employees, tickets, or incidents.'
resource: corpus/tickets/resolution-notes.md
tags:
- tickets
- troubleshooting
- escalation
generated:
  by: process:nexus-okf-exporter
  at: '2026-12-13T12:14:14+00:00'
sources:
- id: doc-vpn-resolution-notes
  title: Synthetic VPN Resolution Notes
  resource: corpus/tickets/resolution-notes.md
x-nexus-tenant-id: demo
x-nexus-acl-tags:
- employee
x-nexus-document-id: doc-vpn-resolution-notes
x-nexus-version: '1.0'
x-nexus-owner: IT Support
x-nexus-source: corpus/tickets/resolution-notes.md
x-nexus-source-type: markdown
x-nexus-checksum: 6024c85ba296761107c462bc112d9254e30749a61c4b9fbb99405c27f2bd6e91
x-nexus-synthetic: true
x-nexus-language: en
x-nexus-metadata-schema-version: 1
---

# Synthetic VPN Resolution Notes

## Synthetic VPN Resolution Notes

> SYNTHETIC DEMO CONTENT. These notes are fictional Acme Corp training material.
> They do not describe real employees, tickets, or incidents.

## Synthetic VPN Resolution Notes > Error 691 after a password reset

**Symptom:** The user can sign in to the account portal but the VPN returns error
691 after a password reset.

**Checks:** Confirm the username, wait five minutes for directory replication,
and retry. If the error persists, ask IT to verify that the VPN account is
active. Do not ask the user to send a password.

**Resolution:** Reactivate the VPN account after identity verification, then ask
the user to reconnect. If the account is already active, escalate to the identity
team with the timestamp and error text.

## Synthetic VPN Resolution Notes > Profile corrupt after an upgrade

**Symptom:** The client opens but the gateway list is empty or the profile cannot
be loaded.

**Checks:** Confirm the client version, restart the client, and reinstall the
profile from the Company Portal.

**Resolution:** Remove the local profile, reinstall the current package, and
import a fresh profile. If the certificate is missing, renew it rather than
copying one from another device.

## Synthetic VPN Resolution Notes > Repeated disconnects on Wi-Fi

**Symptom:** The tunnel drops several times an hour on Wi-Fi but is stable on a
wired connection.

**Checks:** Test a hotspot, check the client log for route or DNS errors, and
confirm that another VPN client is not installed.

**Resolution:** Update the network driver, reconnect, and collect diagnostics if
the drops continue. Escalate to the network team with the gateway name and
timestamps.

## Synthetic VPN Resolution Notes > Internal site fails while public sites work

**Symptom:** The tunnel is connected and public sites load, but one internal
hostname fails.

**Checks:** Reconnect, test the hostname and IP address, and confirm the site is
not restricted to a different access group.

**Resolution:** If the hostname resolves incorrectly, refresh DNS and reconnect.
If only the user is affected, check group membership. If everyone is affected,
escalate to the application owner.

## Synthetic VPN Resolution Notes > Certificate renewal fails

**Symptom:** The Company Portal cannot issue a renewed certificate.

**Checks:** Confirm device identity, disk space, and that the old certificate has
not been manually deleted.

**Resolution:** Re-enroll the device profile and retry. If issuance still fails,
open a security ticket with the certificate expiry date; never request the
private key.

## Synthetic VPN Resolution Notes > Escalation notes

Include the client version, operating system, gateway, exact error, timestamps,
and the checks already completed. Never include passwords, MFA codes, private
keys, or passphrases.

# Citations

[1] corpus/tickets/resolution-notes.md
