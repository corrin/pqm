# Underway OAuth review

Google treats publishing status, branding verification and data access
verification separately. Check the [Verification Center](https://console.cloud.google.com/auth/verification?project=underway-489907)
for the shared project. A successful token refresh establishes access only.

## Scope evidence

| Requested by PQM | Evidence for a reviewer |
| --- | --- |
| `openid`, `userinfo.email` | The collector checks the verified Google email against the enrolled account before it reads or edits contacts. |
| `contacts` | The collector reads Google Contacts to identify participants in Messages and call history. It creates contacts for qualifying new direct senders and appends confirmed identifiers to an explicitly selected contact. Read-only access cannot perform these writes. Matched handles, names and Google contact IDs are sent to the user's Neon database. |
| `gmail.readonly` | The daily Claude export job searches for mail from `mail.anthropic.com` and reads the export confirmation code and download link. The Contacts job does not retrieve messages. The mail import code accepts supplied records. |
| `calendar.events` | A manual check queried the primary calendar. Demonstrate the actual event editing workflow before claiming a need for write access. |

Review the web application's scope requests in Underway as well. Its
calendar provider requests Calendar and Tasks access separately. Check
the production code and consent screen together. Remove unused permissions
or supply evidence of the specific features that require them.

## Submission prerequisites

1. Verify domain ownership for the client and branding URLs. Check each
   registered redirect against the active deployment before retiring any.
2. Check the public homepage in a signed-out session. It must describe the
   app and link to the privacy policy. Review actual data flows, including
   the local grant, contact matches in Neon, retention, sharing and deletion,
   with the owner before publishing a policy.
3. Match every sensitive or restricted scope to a user-visible feature.
   Record the consent flow and those features with non-sensitive example
   data. Never record tokens or callback query strings.
4. Complete branding review before requesting data access review. Check
   whether the deployment requires an independent assessment before
   committing to an assessment or a fee.

Google documents [personal use and restricted scope requirements](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification)
and [the unverified app warning](https://support.google.com/cloud/answer/7454865).
