import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))
import semantic_lane_long as m
def test_merge_list_raws():
    assert m._merge_raws([[{'id':'a'}],[{'id':'b'},{'id':'c'}]]) == [{'id':'a'},{'id':'b'},{'id':'c'}]
def test_merge_str_raws():
    out = m._merge_raws(['[{"id":"a"}]', '[{"id":"b"}]'])
    assert [x['id'] for x in out] == ['a','b']
if __name__ == '__main__':
    test_merge_list_raws(); test_merge_str_raws(); print('ok')
