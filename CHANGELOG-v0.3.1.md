# NemoShell 0.3.1

## Fixes
- Added deterministic website opening intents for `open YouTube in Brave`, `open Google in Brave`, and common domains; accepts the common `opn` typo.
- Added `open_matching_file` for requests such as `open my resume`; searches SQLite first and approved folders second, opens a unique match, and lists candidates when ambiguous.
- Added service-name resolution from the local Service Registry for `run the app called <name>` and Tenglish `on cheyyi` requests.
- Unknown/unregistered services now produce explicit setup guidance instead of passing incomplete service data into the executor.
- Hardened empty/non-string model responses so they produce a useful provider error rather than a `NoneType.strip` traceback.
- Added URL scheme validation and safe browser launching; only HTTP/HTTPS URLs are accepted.

## Verification
- Python compilation passed.
- Automated tests: 23 passed.

Windows-specific application launch and each user's local service configuration still require verification on the target PC.
