# VPN Client Setup — macOS

> SYNTHETIC DEMO CONTENT. This runbook is fictional Acme Corp training material.
> It does not contain real employee data.

## Before you begin

Confirm that your Mac is running a supported macOS release and that you have an
active Acme account. The client requires administrator approval during install.

## Installing the client

1. Open the Company Portal and download **Acme VPN for macOS**.
2. Open the package and approve the installer.
3. Allow the system extension when macOS prompts you.
4. Restart the Mac if the installer asks for it.
5. Open the client and confirm that the Acme gateway is listed.

If macOS blocks the extension, open **System Settings → Privacy & Security** and
allow the Acme VPN software, then restart the client.

## Keychain and certificates

The client stores its certificate in the login keychain. If the client asks for
the keychain password after a macOS upgrade, choose **Always Allow** for the Acme
VPN helper. Do not export the certificate to another device.

If the certificate is missing, reinstall the client profile from the Company
Portal. A manual certificate copy is not supported.

## Connecting and reconnecting

1. Select the Acme gateway and choose **Connect**.
2. Sign in with your Acme username and password.
3. Approve the MFA prompt.
4. Confirm that the menu-bar icon shows a connected tunnel.

After sleep or a Wi-Fi change, the tunnel may show connected while routes are
stale. Disconnect, wait five seconds, and reconnect. If the menu-bar icon is
stuck, quit the client completely and reopen it.

## Troubleshooting

- **Keychain prompt loop:** choose Always Allow, then restart the client.
- **DNS failures:** disconnect and reconnect so the client can refresh the
  internal resolver configuration.
- **Slow internal sites:** test the same site without the VPN to separate a
  server problem from a tunnel problem.
- **Repeated disconnects:** capture the client log from the Help menu and open a
  ticket with the timestamp.

## When to contact support

Contact the IT service desk if the system extension cannot be approved, the
keychain prompt repeats after a restart, or the tunnel drops more than twice in
an hour. Include the macOS version, client version, and the exact error text.
