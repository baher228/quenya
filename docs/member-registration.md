# Quenya registration and Profile

## Release order

1. Back up PostgreSQL. From backend run `python -m app.migrate` as the API database owner and check that migrations `0011_members` and `0012_wardrobe` are present. They enable row security on the four new tables. Keep Data API clients out of these tables. Verify the server can write as owner, and anonymous and signed-in Supabase clients cannot read them. Use encrypted volumes and backups, TLS and a documented backup expiry. SQLite development creates the tables on startup.
2. Deploy the API before iOS. Without Cognito settings, the app uses invitations. Check `GET /api/auth/options` returns an empty object. The API must be served over HTTPS. Forward the real client IP only from a trusted proxy, allow JPEG bodies up to 3 MiB and disable request body logging.
3. Use a dedicated staging Cognito pool first. Deploy the privacy notice and update store disclosures before inviting users to upload photos. Use a separate pool and secrets for production.

## Cognito and provider setup

- Configure email login, email verification, self-registration and recovery. Set up a sending domain, delivery monitoring and signup abuse controls. Use a Cognito prefix domain such as `your-prefix.auth.eu-west-2.amazoncognito.com`. Configure managed login for a confidential app client with authorization code grant, scopes `openid email` and the exact callback `quenya://auth/callback`. Turn off implicit grant. Enable Cognito, Google and SignInWithApple on the client.
- Create Google web OAuth credentials and configure consent. Configure an Apple Services ID linked to the Apple app identifier, the web domain, Team ID, Key ID and private key. Configure the two external providers with the Cognito return URL `https://<pool-domain>/oauth2/idpresponse`. Map email to a writable attribute. Test Apple hidden email and returning users. Store upstream credentials in Cognito.
- In the API runtime set `QUENYA_COGNITO_DOMAIN` (hostname only), `QUENYA_COGNITO_POOL_ID`, `QUENYA_COGNITO_CLIENT_ID` and `QUENYA_COGNITO_CLIENT_SECRET`. Use a secret manager. Never put the secret or Apple key in the app. Give the API role only `cognito-idp:ListUsers` and `cognito-idp:AdminDeleteUser` on that pool for account deletion. Confirm the pool ID belongs to the domain and client.
- Check the [AWS social provider guide](https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-user-pools-social-idp.html), [authorization endpoint](https://docs.aws.amazon.com/cognito/latest/developerguide/authorization-endpoint.html) and [token endpoint](https://docs.aws.amazon.com/cognito/latest/developerguide/token-endpoint.html).

## Access policy

Keep `QUENYA_OPEN_SIGNUP=0` for the private beta. This gates Quenya membership. The hosted service can still create a Cognito identity before Quenya checks membership. Testers redeem an invite, then use top-right avatar → Profile → Connect a sign-in method. Connecting retires the old invite and other Quenya sessions. One pool subject per member. Email matches never merge accounts. Existing testers should connect before signing up separately.

Set `QUENYA_OPEN_SIGNUP=1` to allow a new verified provider session to create a tester account. The client checks state and uses PKCE. The API exchanges the code and reads the subject from Cognito. It issues a Quenya session stored in Keychain. Provider tokens are discarded. The email button opens Cognito managed login, including the signup and recovery links.

## Release checks

- Use the regular Quenya scheme on a physical iPhone. The Demo scheme displays sample screens and cannot sign in with real providers. Test each provider twice, cancel midway, interrupt connectivity and relaunch. Verify returning logins recover the same styles and a revoked account stays blocked.
- Test invitation linking with membership closed, a reused invite, a duplicate connection, and fresh registration with membership open. Confirm no administrator can be created. Check verification and password reset emails.
- Save sizes and measurements, create a new style, then check an existing style stayed unchanged. Replace and delete both photos. Confirm a second account cannot read them. Photos live in private database rows, with a maximum of two per member. No model receives these photos. Define retention and consent before introducing personalised image generation.
- Delete a test account. Confirm sign-in disappears from the pool, sessions fail, and private photos, fit and styles are removed. Check provider-specific revocation before App Store release. Cognito user deletion alone does not revoke an upstream Apple grant. This integration does not hold Apple refresh tokens. Resolve the Apple revocation flow before enabling production Apple signup.
