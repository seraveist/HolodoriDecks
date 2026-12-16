"""Invalid source contracts must stop before normalization can erase their meaning."""
import hashlib
import json
from types import SimpleNamespace

import pytest
from google.protobuf import descriptor_pb2 as pb, descriptor_pool, message_factory

from holodori_decksim import master_source, sync, card_assets


@pytest.fixture
def source(monkeypatch):
    options = pb.FileDescriptorProto(name='options.proto', package='options.master', syntax='proto2')
    options.dependency.append('google/protobuf/descriptor.proto')
    for name, number, kind in [('pk', 51010, 8), ('fk', 51011, 9), ('optional', 51012, 8)]:
        options.extension.add(name=name, number=number, type=kind, label=1, extendee='.google.protobuf.FieldOptions')
    pool = descriptor_pool.DescriptorPool()
    pool.AddSerializedFile(pb.DESCRIPTOR.serialized_pb)
    pool.Add(options)
    cls = message_factory.GetMessageClass(pool.FindMessageTypeByName('google.protobuf.FieldOptions'))
    file = pb.FileDescriptorProto(name='master.proto', package='entity.master', syntax='proto3')
    file.dependency.append('options.proto')
    for name, fields in [('Group', [('id', 9, 'pk', True), ('level', 5, 'pk', True)]),
                         ('Card', [('id', 9, 'pk', True), ('group_id', 9, 'fk', 'Group:id'),
                                   ('optional_group_id', 9, 'fk', 'Group:id')])]:
        message = file.message_type.add(name=name)
        for number, (key, kind, option, value) in enumerate(fields, 1):
            field = message.field.add(name=key, number=number, type=kind, label=1)
            attrs = cls()
            attrs.Extensions[pool.FindExtensionByName('options.master.' + option)] = value
            if key == 'optional_group_id':
                attrs.Extensions[pool.FindExtensionByName('options.master.optional')] = True
            field.options.ParseFromString(attrs.SerializeToString())
    descriptors = pb.FileDescriptorSet()
    descriptors.file.add().ParseFromString(pb.DESCRIPTOR.serialized_pb)
    descriptors.file.extend([options, file])
    raw = descriptors.SerializeToString()
    tables = {'tables/Card.json': [{'id': 'card', 'group_id': 'g'}],
              'tables/Group.json': [{'id': 'g'}, {'id': 'g', 'level': 1}]}
    manifest = dict(schemaVersion=1, masterVersion='b'*64, languages=['kor','eng','jpn'], app={'versionCode': 100},
        files=[dict(path=path, rows=len(rows)) for path,rows in tables.items()], databases=dict(packs=2,tables=2,rows=3))
    report = dict(schemaVersion=1, success=True, state='completed', masterVersion=manifest['masterVersion'],
        languages=manifest['languages'], app=manifest['app'], outputs=manifest['databases'], inputs={'contractRevision':'c'*40})
    contract = dict(schemaVersion=1, app={'versionCode':100}, artifacts={'descriptorSet':{'sha256':hashlib.sha256(raw).hexdigest()}})
    def read(repository, commit, path):
        if repository == master_source.CONTRACT_REPOSITORY:
            return raw if path=='descriptor-set.pb' else json.dumps(contract).encode()
        return json.dumps({'manifest.json':manifest,'report.json':report,**tables}[path]).encode()
    monkeypatch.setattr(master_source,'read_source',read)
    return SimpleNamespace(tables=tables,contract=contract, reader=lambda:master_source.AndroidMaster('a'*40))


def test_declared_composite_keys_allow_repeated_id_and_omitted_zero(source):
    reader=source.reader()
    reader.table('Card.json')
    reader.validate_references(['Card.json'])
    assert len(reader.rows['tables/Group.json'])==2


@pytest.mark.parametrize('mutation', ['duplicate','dangling','missing','type','digest','app'])
def test_invalid_contract_keys_types_and_references_fail_closed(source, mutation):
    if mutation=='duplicate': source.tables['tables/Group.json'][1]={'id':'g'}
    if mutation=='dangling': source.tables['tables/Card.json'][0]['group_id']='missing'
    if mutation=='missing': source.tables['tables/Card.json'][0].pop('group_id')
    if mutation=='type': source.tables['tables/Group.json'][1]['level']='one'
    if mutation=='digest': source.contract['artifacts']['descriptorSet']['sha256']='0'*64
    if mutation=='app': source.contract['app']['versionCode']=101
    with pytest.raises(ValueError):
        source.reader().validate_references(['Card.json'])


def test_empty_optional_reference_is_not_dangling(source):
    source.tables['tables/Card.json'][0]['optional_group_id']=''
    source.reader().validate_references(['Card.json'])


@pytest.mark.parametrize('kind,value', [(3, 9007199254740993),(3,'9223372036854775808'),(5,True),(5,'one'),(5,2**31),(8,1),(9,123)])
def test_scalar_contract_preserves_json_types_and_ranges(source,kind,value):
    with pytest.raises(ValueError,match='scalar'):
        source.reader()._field(value,pb.FieldDescriptorProto(name='value',type=kind))


def test_leader_reference_cannot_become_an_unconditional_bonus():
    with pytest.raises(ValueError,match='missing group'):
        sync._normalize_leader('leader', {'liveSkillTriggerGroupId':'missing','livePassiveSkillEffectGroupId':'bonus'},
            {},{}, {'bonus':[{'value':'500'}]})
    with pytest.raises(ValueError,match='duplicate'):
        sync._data_index([{'id':'same'},{'id':'same'}])


@pytest.mark.parametrize('bad_hash,bad_size',[(True,False),(False,True),(False,False)])
def test_card_bundle_integrity_precedes_decryption(bad_hash,bad_size):
    raw=b'encrypted bundle'
    entry=SimpleNamespace(name='bundle',url='https://example.invalid',
        md5='0'*32 if bad_hash else hashlib.md5(raw).hexdigest(),size=len(raw)+int(bad_size))
    catalog=SimpleNamespace(required=lambda *args:[entry])
    client=SimpleNamespace(get=lambda url:SimpleNamespace(content=raw,raise_for_status=lambda:None))
    calls=[]
    crypto=SimpleNamespace(decrypt=lambda *args:calls.append(args) or b'plain')
    if bad_hash or bad_size:
        with pytest.raises(ValueError): card_assets._download_required_bundle_payloads(catalog,entry,client,crypto)
        assert not calls
    else: assert card_assets._download_required_bundle_payloads(catalog,entry,client,crypto)==[b'plain']
