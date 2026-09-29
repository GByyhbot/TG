"""Conservative tag retention; dry-run unless --apply is supplied."""
import argparse
import json
import re
import subprocess


def obsolete_tags(images, protected, releases=3, rollbacks=2):
    result = []
    for prefix, keep in (('release-', releases), ('prev-', rollbacks)):
        matches = sorted((row for row in images if row['Repository'] == 'tg-tgcollector'
                          and re.fullmatch(prefix + r'\d{8}T\d{6}', row['Tag'])),
                         key=lambda row: row['Tag'], reverse=True)
        result.extend(f"tg-tgcollector:{row['Tag']}" for row in matches[max(1, keep):]
                      if row['ID'] not in protected)
    return result


def command(*args):
    return subprocess.check_output(['docker', *args], text=True)


def main(apply=False):
    images = [json.loads(line) for line in command('image', 'ls', '--no-trunc', '--format', '{{json .}}').splitlines()]
    containers = command('ps', '-aq').split()
    protected = set()
    if containers:
        protected.update(item['Image'] for item in json.loads(command('inspect', *containers)))
    # Keep the current latest image even if temporarily no container exists.
    protected.update(row['ID'] for row in images if row['Repository'] == 'tg-tgcollector' and row['Tag'] == 'latest')
    tags = obsolete_tags(images, protected)
    if apply:
        for tag in tags:
            command('image', 'rm', tag)  # Never --force or a global prune.
    print(json.dumps({'removed' if apply else 'would_remove': tags}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    main(parser.parse_args().apply)
