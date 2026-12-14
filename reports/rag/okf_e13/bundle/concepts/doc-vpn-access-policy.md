---
type: VPN Support Knowledge
title: VPN Access and Retention Policy
description: '> SYNTHETIC DEMO CONTENT. This policy is fictional Acme Corp training
  material. > It does not contain real employee data.'
resource: corpus/policies/vpn-access-policy.md
tags:
- policy
- access
- approval
- retention
generated:
  by: process:nexus-okf-exporter
  at: '2026-12-13T12:14:14+00:00'
sources:
- id: doc-vpn-access-policy
  title: VPN Access and Retention Policy
  resource: corpus/policies/vpn-access-policy.md
x-nexus-tenant-id: demo
x-nexus-acl-tags:
- employee
x-nexus-document-id: doc-vpn-access-policy
x-nexus-version: '1.0'
x-nexus-owner: IT Security
x-nexus-source: corpus/policies/vpn-access-policy.md
x-nexus-source-type: markdown
x-nexus-checksum: a1f7104bc0f3ef2117884240f24714febf8b885d4954a8c880a0426d3e009bf0
x-nexus-synthetic: true
x-nexus-language: en
x-nexus-metadata-schema-version: 1
---

# VPN Access and Retention Policy

## VPN Access and Retention Policy

> SYNTHETIC DEMO CONTENT. This policy is fictional Acme Corp training material.
> It does not contain real employee data.

## VPN Access and Retention Policy > Eligibility

Full-time employees and approved contractors may request remote-access VPN
access when their role requires access to internal systems. Interns and temporary
workers require a sponsor and a documented business need. Shared accounts are
not permitted.

## VPN Access and Retention Policy > Approval

1. The employee submits a request in the access portal.
2. The manager confirms the business need.
3. The system owner approves the specific internal systems.
4. IT Security reviews the request when the role is privileged or the device is
not company-managed.
5. IT Support provisions the account after all approvals are recorded.

Approval is valid for the stated role and device. A new device or a role change
requires a new review.

## VPN Access and Retention Policy > Access lifecycle

VPN access is reviewed every 90 days. Inactive access is disabled after 30 days
without a successful connection, unless the manager records an approved
exception. Access is removed within one business day when an employee leaves or
a contractor engagement ends.

Employees must report a lost or stolen device immediately. IT Support can revoke
the certificate and disable the account without waiting for the next review.

## VPN Access and Retention Policy > Retention

VPN connection metadata is retained for 90 days for security investigations and
capacity planning. Authentication logs are retained for 180 days. Ticket records
are retained for two years. Raw network traffic is not retained unless a specific
investigation has been approved by IT Security and Legal.

Synthetic corpus content and experiment reports are retained with the project
repository but contain no real employee data.

## VPN Access and Retention Policy > Contractors

Contractors must use a company-managed device or a device approved by IT
Security. The sponsor is responsible for confirming that access ends when the
engagement ends. Contractors may not request full-tunnel access unless the
contract explicitly requires it.

## VPN Access and Retention Policy > Exceptions

Exceptions to eligibility, device, or retention rules require written approval
from IT Security and the business owner. Exceptions are reviewed at least every
90 days. A verbal request is not an approval.

## VPN Access and Retention Policy > Reporting

Report suspected unauthorized access, a lost device, or a certificate compromise
to the IT service desk immediately. Do not wait for the next access review. The
service desk will open a security incident and coordinate with IT Security.

## VPN Access and Retention Policy > Related documents

- VPN Client Setup — Windows
- VPN Client Setup — macOS
- VPN Frequently Asked Questions

# Citations

[1] corpus/policies/vpn-access-policy.md
