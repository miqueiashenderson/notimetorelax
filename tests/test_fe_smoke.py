def test_projetos_page_has_board_and_no_inline_scripts(client, workspace, members):
    resp = client.get(f"/workspace/{workspace.slug}/projetos")
    assert resp.status_code == 200
    assert 'id="board"' in resp.text
    assert "<script>" not in resp.text  # no inline executable scripts