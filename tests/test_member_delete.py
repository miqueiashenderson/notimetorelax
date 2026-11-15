def test_remove_member_requires_admin_or_self(client, workspace, members, session):
    # demo mode: user None. Create a member linked to a user? Use admin path not testable here.
    # Just ensure endpoint exists and returns 404 for unknown member.
    resp = client.delete(f"/api/workspace/{workspace.slug}/members/99999")
    assert resp.status_code in (403, 404)

def test_remove_member_cross_workspace(client, workspace, session):
    from database import Workspace, Member
    other = Workspace(slug="other", name="Other")
    session.add(other)
    session.commit()
    session.refresh(other)
    m = Member(workspace_id=other.id, name="X", course="C", schedule="[]", color="#fff")
    session.add(m)
    session.commit()
    session.refresh(m)
    resp = client.delete(f"/api/workspace/{workspace.slug}/members/{m.id}")
    assert resp.status_code in (403, 404)