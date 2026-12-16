#!/bin/sh
# Publish the owner's skills and push to GitHub.
# The mirror cvfile copies every skill except a directory named synced.
# guard.sh then refuses the push if that directory is present, or if a
# licence file reserves all rights to someone other than the owner.
echo "https://github.com/marcelocantos/skills"
exec cv -C ~/work/github.com/marcelocantos/skills/
