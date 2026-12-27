# NemoShell v0.2.1 — corrected search patch

- Fix: approved-root filtering now happens before search result limits.
- Fix: latest-file queries no longer truncate globally before applying root scope.
- Regression tests cover more than 1,500 unrelated search matches and more than 5,000 newer out-of-scope files.
- No settings, API credentials, or user database are replaced.

This remains a source overlay; Windows GUI and application launching must be verified on the target PC.
