import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_projetos_js_ids_exist_in_template():
    js = (ROOT / "static" / "projetos.js").read_text()
    html = (ROOT / "templates" / "projetos.html").read_text()
    base_html = (ROOT / "templates" / "base.html").read_text()
    ids = set(re.findall(r'id="([^"]+)"', html))
    ids.update(re.findall(r'id="([^"]+)"', base_html))
    refs = set(re.findall(r"\$\('([^']+)'\)", js))
    dinamicos = {"tTitle", "tDescription", "newCheck", "newComment", "newLinkTitle",
                 "newLinkUrl", "tAssigneeType", "tColumn", "tDue", "tMember",
                     "tPriority", "tSprint", "tTeam", "wrapMember", "wrapTeam", "spaceIcon",
                     "btnCreateFirstProject", "newDepTask", "tParent", "timerDescription", "timerLive",
                     "btnTaskManageLabels", "taskLabelsPick"}
    faltando = sorted(refs - ids - dinamicos)
    assert not faltando, f"IDs referenciados em projetos.js ausentes no template: {faltando}"
