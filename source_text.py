"""Preserve wording at the source boundary. Never log rejected input."""
import re

CREDENTIAL = re.compile(r"""(?ix)
    (?:password|passcode|passwd|secret|api[_ -]?key|access[_ -]?token|refresh[_ -]?token|session[_ -]?(?:key|id|token)|cookie)
       ["']?\s*(?:[:=]|\bis\b)\s*\S+
  | \b(?:bearer|authorization:\s*basic)\s+[a-z0-9+/_.=-]{8,}
  | (?:postgres(?:ql)?|https?)://[^/\s]+:[^@\s]+@
  | [?#&](?:key|token|code|auth|sig|signature|session|ticket|access_token|id_token)=[^\s&]+
  | -----BEGIN[^\n]*PRIVATE\sKEY-----
  | \b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-|AKIA|eyJ)[a-z0-9_./+-]{12,}
  | \b(?!call_[0-9a-f]{32}\b)(?![0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b)[a-z0-9_-]{36,}\b
  | \b(?:otp|2fa|mfa|one[ -]?time|verification|security|authentication|log[ -]?in|sign[ -]?in|confirmation|reset|access)[ -]?(?:code|key|pin|link)\b
  | \b(?:code|pin)\b.{0,24}\d{3,}
  | \b\d{4,8}\b.{0,40}\b(?:code|pin|otp|verify|share|login)\b
  | ^\s*\d{4,8}\s*$
  | https?://[^\s]+(?:/auth/|/reset/|/magic/|/login/|/invite/|[?#][^\s]{20,}|/[a-z0-9_-]{36,})
""")


def wording(value):
    if value is None:
        return {}
    if not isinstance(value, str):
        raise TypeError("Expected source text")
    if "\x00" in value:
        return {"withheld": "invalid_character"}
    if CREDENTIAL.search(value):
        return {"withheld": "possible_credential"}
    return {"body": value}
