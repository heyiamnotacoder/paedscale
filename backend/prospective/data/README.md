# Real study data (never committed)

Real, de-identified records go here **only on an AIIMS machine**, one JSON file per child per
course (or one JSON list), after `prospective.schema.validate_record` passes for every record.
Git ignores everything in this folder except this README, and a test fails if anything else
is committed. The key linking study IDs to patients is never stored here: it stays with the
principal investigator at AIIMS.
