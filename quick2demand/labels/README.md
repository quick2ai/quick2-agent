# labels/

Label sheets (`<pack_id>.csv`) contain verbatim public quotes with source links and are git-ignored.
They stay on the tailnet. Export with `python3 -m q2d.cli labels export --pack <pack_id>`,
fill the `label_*` columns, import with `python3 -m q2d.cli labels import <file> --labeler <name>`,
then `python3 -m q2d.cli labels agreement --pack <pack_id>` against the 85% intent / 80% feature gate.
