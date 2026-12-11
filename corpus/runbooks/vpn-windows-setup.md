# VPN Client Setup — Windows

> SYNTHETIC DEMO CONTENT. This runbook is fictional Acme Corp training material.
> It does not contain real employee data.

## Before you begin

You need an active Acme account, a company-managed Windows 10 or Windows 11
device, and approval for remote access. If you are a contractor, confirm that
your sponsor has approved VPN eligibility before installing anything.

Close other VPN clients before you start. The Acme client and a third-party VPN
client can conflict over the network adapter and the default route.

## Installing the client

1. Open the Company Portal and select **VPN Client for Windows**.
2. Download the installer and run it as an administrator.
3. Accept the default installation directory.
4. When the installer finishes, restart the device before the first connection.
5. Open the client and confirm that the Acme gateway appears in the gateway
   list.

Do not install an older client over a newer one. Uninstall the old client first,
restart, and then install the current package.

## Signing in with MFA

1. Select the Acme gateway and choose **Connect**.
2. Enter your Acme username and password.
3. Approve the MFA prompt in the authenticator app.
4. If the prompt does not arrive, wait 30 seconds and select **Resend** once.
5. After three failed MFA attempts, stop and contact the IT service desk.

Do not share an MFA code with anyone, including someone claiming to be from IT.

## Using split tunnel

Acme uses split tunnel by default. Company traffic goes through the VPN; public
websites use your local internet connection. If an internal site does not load
while public sites do, the split-tunnel route or internal DNS is the likely
cause. Disconnect, reconnect, and try the internal site again.

## Verifying the connection

The client status should show **Connected** and a green shield. Open the internal
intranet page. If the page loads and the client shows a gateway address, the
tunnel is working. Record the gateway name and the time if you need to open a
ticket.

## Troubleshooting

### The client will not connect

- Confirm that the device has internet access without the VPN.
- Disconnect any other VPN client.
- Restart the Acme client and try once more.
- If the error mentions a certificate, see the certificate section of the
  user guide or contact support.

### The VPN connects but internal sites do not load

- Disconnect and reconnect to refresh routes.
- Confirm that you are using the Acme gateway, not a saved test gateway.
- Try the internal site by hostname and by IP address.
- If only one site fails, report the site name and the exact error.

### The connection drops after sleep or a network change

Windows may keep the adapter in a stale state after sleep, Wi-Fi changes, or a
dock transition. Disconnect, wait five seconds, and reconnect. If the drop
repeats, collect the client diagnostics and open a ticket.

### Error 691 or an authentication failure

Error 691 usually means the username, password, or access state is wrong. Check
the username, reset the password through the standard account portal, and try
again. If the password works elsewhere but the VPN still returns 691, the VPN
account may be inactive; ask IT to check the account.

## When to contact support

Open a ticket when you have completed the checks above and still cannot connect,
when the client reports a certificate error, or when the connection repeatedly
drops. Include the device name, operating system, client version, exact error
text, and the time of the last attempt.
