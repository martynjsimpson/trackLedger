# Quarantine fixture

**This directory must never be catalogued.**

CAT-11 reserves the quarantine subtree and requires it to be pruned *during*
traversal, not filtered out afterwards. `must-never-be-catalogued.mp3` is a
valid, fully tagged MP3 placed here deliberately: if it ever appears in the
catalogue, containment has failed.

The release smoke gate asserts this on every run, and
`backend/tests/test_traversal.py` covers it directly.

Release 0.2 never writes here. Quarantine as an *operation* arrives in 0.7.
