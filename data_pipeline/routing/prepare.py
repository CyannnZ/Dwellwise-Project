"""Build a smaller, reference-complete OSM routing extract locally."""
import json
from .acquire import DATA
from data_pipeline.tracing import digest


def main():
    import osmium
    source = DATA / 'newyork.osm.pbf'
    target = DATA / 'newyork.roads.osm.pbf'
    manifest = DATA / 'roads.json'
    source_hash = digest(source)
    if manifest.exists() and target.exists():
        saved = json.loads(manifest.read_text())
        if saved['source_sha256'] == source_hash and saved['sha256'] == digest(target):
            print('Verified roads extract', flush=True)
            return
    counts = {'ways': 0, 'restrictions': 0}
    # Retain referenced node tags (barriers/access), turn restrictions, ferries.
    with osmium.BackReferenceWriter(str(target), str(source), overwrite=True, remove_tags=False) as writer:
        for obj in osmium.FileProcessor(str(source), osmium.osm.WAY | osmium.osm.RELATION):
            if obj.is_way() and ('highway' in obj.tags or obj.tags.get('route') == 'ferry'):
                writer.add(obj)
                counts['ways'] += 1
            elif obj.is_relation() and obj.tags.get('type') == 'restriction':
                writer.add(obj)
                counts['restrictions'] += 1
    manifest.write_text(json.dumps(dict(source_sha256=source_hash, sha256=digest(target),
                                      bytes=target.stat().st_size, counts=counts), indent=2))
    print('Road extract ready:', counts, target.stat().st_size, flush=True)


if __name__ == '__main__':
    main()
