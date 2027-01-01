# Switching on Outlook sign-in

Microsoft doesn't let apps read Outlook with a password any more. JOEL uses Microsoft's own sign-in page instead, and
for that Microsoft wants to know the app. Whoever publishes JOEL does this once; the people who use him never see it.

1. Open <https://entra.microsoft.com> and sign in. Microsoft may ask you to create a free directory first.
2. Go to **App registrations** and choose **New registration**.
3. Name it `JOEL`. Under supported account types, pick the one for **any organizational directory and personal Microsoft accounts**.
4. Under redirect URI, choose **Mobile and desktop applications** and enter `http://localhost`. Register.
5. Under **Authentication**, set **Allow public client flows** to **Yes**.
6. Under **API permissions**, add these Microsoft Graph **delegated** permissions: `User.Read`, `Mail.Read`, `Mail.Send`,
   `Calendars.Read` and `offline_access`.
7. Copy the **Application (client) ID** from the overview page into `config.py`:

   ```python
   MICROSOFT_CLIENT_ID = "00000000-0000-0000-0000-000000000000"
   ```

The ID isn't a secret, so it can be in the public repository. Don't create a client secret: a desktop app can't keep one,
and JOEL doesn't use one (he uses PKCE).

Until this is filled in, Outlook **calendars** still work with their ICS link, and the Outlook button says why sign-in is off.
Some workplaces only allow apps their own IT department has approved.
