# Release readiness

Use the same source revision for the installer, package and verification report.

## Contents

- Verify package, plugin, installer and changelog versions. Run `uv lock --check`.
- Review changed and new files. Scan the publication tree and history for secrets, without printing suspected values.
- Review images, videos and reports. Use fictional profiles, remove private paths, credentials and account or customer data.
- Assemble verified artifacts, release notes and hashes in a dedicated directory. Exclude local profiles, histories and recordings.
- If an actual secret exists in history, coordinate revocation with its owner. Editing current files does not erase earlier copies.

## Verification

- Follow the [Windows release guide](windows-release.md). Verify the offline demo, first Hermes startup, MCP integration, a bound window and cancellation.
- Test normal installation in a clean Windows environment. Record portable checks and development-machine checks separately.
- Record apps that refuse background input and instances where human intervention is necessary.
- Verify links, version names and hashes. Confirm public download availability.

## Public results

Follow the [comparison protocol](comparison-protocol.md). Mark demos, synthetic examples and pilots. Repeat relevant checks when the distributed build changes.
