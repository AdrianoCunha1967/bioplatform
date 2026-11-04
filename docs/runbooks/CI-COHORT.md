# Reviewed offline test cohort

`tests/offline-cohort.json` lists the tests that discovery must retain. The first
310 IDs come from the successful clean CI-step qualification of broker code
`3816c97771e007c8e5b5f7207783027e4afa5be8`; its engineering log SHA-256 is
`422ae368b7c2c5836051cfd411b5d8e65243fda51efce6679a8d207f6c829e50`.
Nine focused cohort regressions are also required, giving 319 declared IDs.
This inventory is a reviewed expectation; its presence is not an execution receipt.

The workflow checks required module files, dynamic discovery of every test file,
unique discovered IDs, inclusion of every manifest ID and execution of exactly
the discovered number of cases. Existing rejection of skips, expected failures,
errors, failures and unexpected successes remains. Additional tests are allowed.
Deleting or replacing a known test cannot pass merely by keeping the total high.

When a test is intentionally renamed, replaced or removed, review the manifest
change together with the test change and explain what coverage is preserved.
The workflow's minimum cohort size is a second guard against accidental inventory
truncation. Neither the manifest nor this minimum should be regenerated or lowered
automatically to make a failing run green. New tests may be added to the manifest
to protect them in future revisions.

The nine regressions cover same-count substitution, whole-module removal,
additional cases, duplicate IDs and invalid/empty manifest inputs. They test the
cohort guard; the full workflow run must separately prove wiring and discovery.
Network guards, pinned dependencies, triggers and permissions are unchanged.

This is a follow-up to PR #12 and DV-10 in issue #14. Integrate after the broker
candidate; it does not change branch protection (D3), production services, agent
authority, provider credentials or deployment. Undo only this follow-up commit
to restore the previous CI policy; keep the broker code and original tests.
