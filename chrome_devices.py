"""Resolve Chrome History origins against the enrolled profile's Sync clients."""
from hashlib import sha256
import json


def origin_id(guid):
    return sha256(guid.encode()).hexdigest()[:24]


def local_origins(profile):
    prefs = json.loads((profile/'Preferences').read_text(encoding='utf8'))
    entries = prefs.get('sync', {}).get('local_device_guids_with_timestamp', [])
    return sorted({origin_id(entry['cache_guid']) for entry in entries if entry.get('cache_guid')})


def device_type():
    # Chromium components/sync/protocol/device_info_specifics.proto
    from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
    proto = descriptor_pb2.FileDescriptorProto(name='device.proto', syntax='proto2')
    msg = proto.message_type.add(name='DeviceInfoSpecifics')
    for name, number, kind in [('guid',1,9), ('name',2,9), ('os',19,5), ('form',20,5)]:
        msg.field.add(name=name, number=number, type=kind, label=1)
    desc = descriptor_pool.DescriptorPool().Add(proto)
    return message_factory.GetMessageClass(desc.message_types_by_name[msg.name])


def devices(profile):
    from dfindexeddb.leveldb.record import FolderReader
    message = device_type()
    systems = {1:'Windows',2:'macOS',3:'Linux',4:'ChromeOS',5:'Android',
               6:'iOS',7:'ChromeOS',8:'Fuchsia'}
    forms = {1:'computer',2:'phone',3:'tablet',4:'car',5:'wearable',6:'TV'}
    result = {}
    # Parse active records read-only. Opening the store as a LevelDB client
    # would contend with Chrome for its exclusive lock.
    latest = {}
    reader = FolderReader(profile/'Sync Data'/'LevelDB')
    for entry in reader.GetRecords(use_manifest=True):
        r = entry.record
        if entry.recovered or not r.key.startswith(b'device_info-dt-'):
            continue
        if r.key not in latest or r.sequence_number > latest[r.key].sequence_number:
            latest[r.key] = r
    for key, record in latest.items():
        if not record.record_type:
            continue
        info = message.FromString(record.value)
        if not info.guid or key != b'device_info-dt-'+info.guid.encode():
            raise ValueError('Chrome device identifier mismatch')
        result[origin_id(info.guid)] = [info.name.strip()[:120],
            systems.get(info.os,''), forms.get(info.form,'')]
    if not result:
        raise ValueError('No Chrome device records')
    return result
