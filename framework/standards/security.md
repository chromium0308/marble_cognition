# Security: keys, repos, other people's work

- **Secrets never touch git:** not in code, commits, issues, PR descriptions, logs or chat. Keep them in a git-ignored
  `.env` (with an `.env.example` listing names only) or a secret store.
- **Rotate any key that was ever printed, pasted or committed,** even into a private place.
- **Narrowest token:** fine-grained, only the repos and permissions a machine needs, with an expiry. Borrowed or untrusted
  machines get no platform keys.
- **Repos start private.** Verify visibility before telling anyone a repo is private (we didn't, once, and our strategy
  was readable all weekend). [F15]
- **Other teams' work:**
  - **OK:** public, licensed work that the event's rules allow, credited.
  - **Never:** private or unpublished work, anything the rules forbid, copying another team's live submission, or blending
    other teams' predictions. Identical or near-identical submissions get disqualified, even when the similarity came
    from an AI tool. [F12]
