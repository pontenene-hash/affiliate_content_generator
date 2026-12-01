import base64
import copy
import json
from unittest.mock import Mock

import pytest

import product_registry as registry

ROW={'id':'product_1','name':'商品','enabled':False}


def test_identical_merge_duplicate_can_be_repaired_without_reactivating_or_modifying_input():
    payload={'products':[ROW,copy.deepcopy(ROW),{'id':'product_2','enabled':True}], 'schema':1}
    before=copy.deepcopy(payload)
    merged,count=registry.deduplicate_identical_registry(payload)
    assert count==1 and len(merged['products'])==2
    assert merged['products'][0]['enabled'] is False
    assert payload==before and merged['schema']==1


@pytest.mark.parametrize('field,value',[('enabled',True),('name','違う商品'),('affiliate_url','https://other.example/ad')])
def test_conflicting_duplicate_never_silently_selects_a_record(field,value):
    other=dict(ROW,**{field:value})
    with pytest.raises(ValueError):registry.deduplicate_identical_registry({'products':[ROW,other]})


@pytest.mark.parametrize('payload',[{},[],{'products':{}},{'products':[ROW,ROW]},
    {'products':[{'id':'x','enabled':'false'}]},{'products':[{'id':''}]},{'products':[None]}])
def test_invalid_local_and_remote_registries_fail_closed(monkeypatch,tmp_path,payload):
    monkeypatch.setattr(registry,'FILE',tmp_path/'products.json')
    registry.FILE.write_text(json.dumps(payload))
    monkeypatch.setattr(registry,'github_config',lambda:None)
    with pytest.raises(ValueError):registry.read_items()
    monkeypatch.setattr(registry,'github_config',lambda:('fake','owner/repo','v2'))
    get=Mock(return_value=Mock(status_code=200,json=lambda:{'content':base64.b64encode(json.dumps(payload).encode()).decode()}))
    monkeypatch.setattr(registry.requests,'get',get)
    with pytest.raises(ValueError):registry.read_items()


def test_invalid_registry_cannot_replace_local_or_trigger_remote_write(monkeypatch,tmp_path):
    monkeypatch.setattr(registry,'FILE',tmp_path/'products.json')
    monkeypatch.setattr(registry,'github_config',lambda:None)
    registry.write_items([ROW]);before=registry.FILE.read_bytes()
    with pytest.raises(ValueError):registry.write_items([ROW,ROW])
    assert registry.FILE.read_bytes()==before
    monkeypatch.setattr(registry,'github_config',lambda:('fake','owner/repo','v2'))
    request=Mock(side_effect=AssertionError('Network forbidden'))
    monkeypatch.setattr(registry.requests,'get',request);monkeypatch.setattr(registry.requests,'put',request)
    with pytest.raises(ValueError):registry.write_items([ROW,ROW])
    request.assert_not_called()


def test_local_registry_write_failure_preserves_previous_file(monkeypatch,tmp_path):
    import batch_safety
    monkeypatch.setattr(registry,'FILE',tmp_path/'products.json')
    monkeypatch.setattr(registry,'github_config',lambda:None)
    registry.write_items([ROW]);before=registry.FILE.read_bytes()
    monkeypatch.setattr(batch_safety.os,'replace',lambda *a:(_ for _ in ()).throw(OSError('disk failure')))
    with pytest.raises(OSError):registry.write_items([])
    assert registry.FILE.read_bytes()==before


def test_string_false_is_not_accepted_as_an_enabled_checkbox():
    with pytest.raises(ValueError):
        registry.normalize_item('商品','暮らし','https://example.com','https://px.a8.net/svt/ejp?a8mat=abc',enabled='false')


def test_existing_records_without_enabled_field_keep_legacy_behavior():
    assert registry.registry_items({'products':[{'id':'legacy'}]})==[{'id':'legacy'}]
