(function () {
    function showError(msg) {
        let box = document.getElementById("landingErro");
        if (!box) {
            box = document.createElement("div");
            box.id = "landingErro";
            box.className = "erro";
            const card = document.querySelector(".card");
            if (card) {
                card.insertBefore(box, card.firstChild);
            }
        }
        box.textContent = msg;
        box.style.display = "block";
    }

    function showConfirm(msg, onOk) {
        let backdrop = document.getElementById("confirmBackdrop");
        if (!backdrop) {
            backdrop = document.createElement("div");
            backdrop.id = "confirmBackdrop";
            backdrop.className = "modal-backdrop";
            backdrop.style.display = "flex";
            backdrop.innerHTML = '<div class="modal"><p id="confirmMsg"></p><div style="display:flex;gap:8px;justify-content:flex-end;margin-top:12px;"><button class="btn" id="confirmCancel">Cancelar</button><button class="btn btn-primary" id="confirmOk">OK</button></div></div>';
            document.body.appendChild(backdrop);
        }
        backdrop.style.display = "flex";
        document.getElementById("confirmMsg").textContent = msg;
        const okBtn = document.getElementById("confirmOk");
        const cancelBtn = document.getElementById("confirmCancel");
        const cleanup = function () {
            backdrop.style.display = "none";
            okBtn.onclick = null;
            cancelBtn.onclick = null;
        };
        okBtn.onclick = function () { cleanup(); onOk(); };
        cancelBtn.onclick = cleanup;
    }

    let creating = false;
    async function criarWorkspace(e) {
        if (e) { e.preventDefault(); }
        if (creating) { return false; }
        const nome = document.getElementById("nome").value.trim();
        if (!nome) { return false; }
        const baseSlug = slugify(nome);
        const password = document.getElementById("createPassword").value.trim();
        const btn = document.querySelector("#createForm button[type=submit]");
        creating = true;
        if (btn) { btn.disabled = true; btn.textContent = "Criando..."; }

        try {
            const check = await fetch("/api/workspace/" + encodeURIComponent(baseSlug) + "/exists");
            const checkData = await check.json();
            if (checkData && checkData.exists) {
                const msg = 'O workspace "' + checkData.name + '" já existe!\n\nDeseja acessar o workspace existente?';
                await new Promise(function (resolve) {
                    showConfirm(msg, function () { window.location.href = "/workspace/" + checkData.slug + "/home"; resolve(); });
                    document.getElementById("confirmCancel").onclick = function () { document.getElementById("confirmBackdrop").style.display = "none"; resolve(); };
                });
                creating = false;
                if (btn) { btn.disabled = false; btn.textContent = "Criar workspace"; }
                return false;
            }
        } catch (err) { /* ignore */ }

        const form = new FormData();
        form.append("name", nome);
        if (password) { form.append("password", password); }
        try {
            const r = await fetch("/api/workspace", { method: "POST", body: form });
            const data = await r.json();
            if (data && data.erro) { showError(data.erro); return false; }
            window.location.href = "/workspace/" + data.slug + "/home";
        } catch (err) {
            showError("Erro ao criar workspace.");
        } finally {
            creating = false;
            if (btn) { btn.disabled = false; btn.textContent = "Criar workspace"; }
        }
        return false;
    }

    function acessarWorkspace(e) {
        if (e) { e.preventDefault(); }
        let slug = document.getElementById("slug").value.trim();
        if (!slug) { return false; }
        slug = slug.replace(/^.*\/workspace\//, "").replace(/\/+$/, "").trim();
        slug = slugify(slug);
        if (!slug) { return false; }
        window.location.href = "/workspace/" + slug + "/home";
        return false;
    }

    document.addEventListener("DOMContentLoaded", function () {
        const createForm = document.getElementById("createForm");
        if (createForm) { createForm.addEventListener("submit", criarWorkspace); }
        const accessForm = document.getElementById("accessForm");
        if (accessForm) { accessForm.addEventListener("submit", acessarWorkspace); }
        document.addEventListener("keydown", function (e) {
            if (e.key === "Enter") {
                const nome = document.getElementById("nome").value.trim();
                const slug = document.getElementById("slug").value.trim();
                if (nome && !slug) { criarWorkspace(e); }
                else if (slug) { acessarWorkspace(e); }
            }
        });
    });
})();