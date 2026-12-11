# Verification: files, submissions, claims

- **md5 every deliverable,** and post the md5 with every claim about it ("submitted X" means nothing without it).
- **Byte-identical rebuild** on a second machine (or by a second agent) before submitting. Keep a manifest with the
  exact recipe and the input md5s. Leave build timestamps out of fingerprints.
- **Independent precheck** by someone other than the builder: row count, unique IDs, ID set == expected, row order,
  finite values, ranges, no ties where ties are invalid.
- **Semantic alignment check:** a column scrambled across rows passes every shape check. Check that predictions
  correlate with a reference model similarly on validation and on the target.
- **Pin your environment.** In one contest, the same merge script certified 1,000 items in the pinned environment but
  only 971 with slightly different library versions, giving a silently wrong total. Make scripts refuse to run
  outside the pinned versions. [F26]
- **Know which file counts** (best, last, chosen), and record the md5 of the one that does.
- **Facts vs inference:** label every claim. Facts carry a source (a file, a commit, a URL); inferences say so.
