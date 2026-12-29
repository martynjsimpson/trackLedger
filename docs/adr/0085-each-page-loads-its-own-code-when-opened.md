# 0085. Each page loads its own code when it is opened, and one boundary catches a page that fails

**Status:** Accepted
**Date:** 2026-12-29
**Deviates from specification:** No

**Decision:** Every page except sign-in is loaded with `React.lazy` when it is first opened. One error boundary
around the page area, inside the navigation and the player, says the page could not be shown and offers a reload. It
never reloads by itself.

**Forced-by:** The interface is one 849 kB script, over the 700 kB limit, and every new page adds to it. Once pages
load separately, a browser left open across a deployment asks for files that no longer exist.

**Rejected:**

- Raising the limit: the script keeps growing, and the warning stops meaning anything.
- Splitting libraries into their own files: quietens the warning, but the browser still loads everything at the start.
- Loading sign-in the same way: it is shown outside the boundary, so a failure there would leave a blank screen.
- Reloading automatically: stops the music, empties the queue, loses unsaved naming edits, and can loop.
- Trying the page again without a reload: React keeps a failed load, and after a deployment the old file is gone.
- An error boundary package, or a router: a small class component is enough.

**Consequences:** A new page is added as a lazy one. The first visit to a page may show a brief loading state.
Opening another page clears the error, and music plays on, because the boundary holds only the page. The message is
the same for a page that did not load and one that crashed, so it must be true of both, and it must say that
reloading stops playback and loses unsaved edits. A failure in the player or navigation is still not caught. The
limit stays at 700 kB and now applies to the largest file.

**Verification:** Built from a copy of the frontend on 2026-12-29, with Overview still in the main script: the
largest script went from 849 kB to 548 kB (249 kB to 166 kB compressed), pages were 5 to 46 kB each, and the warning
went. Read from `frontend/nginx.conf`: `index.html` is always checked again, so a reload gets the new version, and a
missing script answers 404. **Not verified:** the boundary itself, or a real deployment under an open browser.
