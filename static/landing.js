(function () {
    const SLUG_MIN = 3;
    const SLUG_MAX = 40;
    const SLUGS_RESERVADOS = [
        "api", "auth", "login", "logout", "static", "admin", "workspace",
        "criar", "novo", "settings", "config", "home", "upload", "escala", "projetos",
    ];
    const TEXTO_STATUS_PADRAO = "O link é gerado a partir do nome e pode ser editado.";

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

    function hideError() {
        const box = document.getElementById("landingErro");
        if (box) {
            box.style.display = "none";
        }
    }

    function sanitizarSlug(texto) {
        return String(texto || "").toLowerCase().trim()
            .normalize("NFD").replace(/[\u0300-\u036f]/g, "")
            .replace(/[^a-z0-9\s_-]/g, "")
            .replace(/[\s_]+/g, "-")
            .replace(/-+/g, "-")
            .replace(/^-+/, "");
    }

    function validarSlug(slug) {
        let erro = null;
        if (!slug) {
            erro = "Use ao menos uma letra ou número no link do workspace.";
        } else if (slug.length < SLUG_MIN) {
            erro = "O link deve ter ao menos " + SLUG_MIN + " caracteres.";
        } else if (slug.length > SLUG_MAX) {
            erro = "O link deve ter no máximo " + SLUG_MAX + " caracteres.";
        } else if (SLUGS_RESERVADOS.indexOf(slug) >= 0) {
            erro = "Este link é reservado. Escolha outro.";
        }
        return erro;
    }

    function statusSlug(msg, tipo) {
        const status = document.getElementById("slugStatus");
        if (status) {
            status.textContent = msg;
            status.className = "slug-status" + (tipo ? " " + tipo : "");
        }
    }

    let slugEditado = false;
    let verificacaoAtual = 0;
    let timerVerificacao = null;

    function verificarSlug() {
        const input = document.getElementById("createSlug");
        const slug = slugify(input ? input.value : "");
        const erro = validarSlug(slug);
        if (erro) {
            statusSlug(erro, "bad");
        } else {
            statusSlug("Verificando disponibilidade...", "");
            verificacaoAtual += 1;
            const seq = verificacaoAtual;
            fetch("/api/workspace/" + encodeURIComponent(slug) + "/exists")
                .then(function (r) { return r.json(); })
                .then(function (data) {
                    if (seq === verificacaoAtual) {
                        if (data && data.exists) {
                            statusSlug("Este link já está em uso. Escolha outro.", "bad");
                        } else {
                            statusSlug("Link disponível.", "ok");
                        }
                    }
                })
                .catch(function () {
                    if (seq === verificacaoAtual) {
                        statusSlug("Não foi possível verificar o link agora.", "");
                    }
                });
        }
    }

    function agendarVerificacaoSlug() {
        clearTimeout(timerVerificacao);
        timerVerificacao = setTimeout(verificarSlug, 400);
    }

    function aoDigitarNome() {
        const nome = document.getElementById("nome");
        const inputSlug = document.getElementById("createSlug");
        if (nome && inputSlug && !slugEditado) {
            inputSlug.value = sanitizarSlug(nome.value).slice(0, SLUG_MAX);
            agendarVerificacaoSlug();
        }
    }

    function aoDigitarSlug() {
        const inputSlug = document.getElementById("createSlug");
        if (inputSlug) {
            const limpo = sanitizarSlug(inputSlug.value).slice(0, SLUG_MAX);
            if (limpo !== inputSlug.value) {
                inputSlug.value = limpo;
            }
            if (limpo) {
                slugEditado = true;
                agendarVerificacaoSlug();
            } else {
                slugEditado = false;
                aoDigitarNome();
            }
        }
    }

    function mostrarSucesso(data) {
        const link = window.location.origin + "/workspace/" + data.slug;
        const painelCriacao = document.getElementById("createPanel");
        const painelSucesso = document.getElementById("createSuccess");
        const abrir = document.getElementById("successOpen");
        const privacidade = document.getElementById("successPrivacy");

        document.getElementById("successName").textContent = data.name;
        document.getElementById("successLink").textContent = link;
        if (data.has_password) {
            privacidade.textContent = "Protegido por senha: só entra quem souber a senha.";
        } else {
            privacidade.textContent = "Sem senha: qualquer pessoa com o link entra no workspace. Como criador, você pode definir uma senha depois.";
        }
        abrir.href = "/workspace/" + data.slug + "/home";
        painelCriacao.hidden = true;
        painelSucesso.hidden = false;
        abrir.focus();
    }

    function copiarLinkSucesso() {
        const link = document.getElementById("successLink").textContent;
        const btn = document.getElementById("successCopy");
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(link).then(function () {
                const anterior = btn.textContent;
                btn.textContent = "Link copiado!";
                setTimeout(function () { btn.textContent = anterior; }, 2500);
            }).catch(function () {
                prompt("Copie o link do workspace:", link);
            });
        } else {
            prompt("Copie o link do workspace:", link);
        }
    }

    function criarOutroWorkspace() {
        const form = document.getElementById("createForm");
        if (form) {
            form.reset();
        }
        slugEditado = false;
        verificacaoAtual += 1;
        clearTimeout(timerVerificacao);
        statusSlug(TEXTO_STATUS_PADRAO, "");
        hideError();
        document.getElementById("createSuccess").hidden = true;
        document.getElementById("createPanel").hidden = false;
        document.getElementById("nome").focus();
    }

    let creating = false;
    async function criarWorkspace(e) {
        if (e) { e.preventDefault(); }
        if (creating) { return false; }
        hideError();

        const nomeInput = document.getElementById("nome");
        const slugInput = document.getElementById("createSlug");
        const nome = nomeInput ? nomeInput.value.trim() : "";
        const slugTexto = slugInput && slugInput.value.trim() ? slugInput.value : nome;
        const slug = slugify(slugTexto);
        const password = document.getElementById("createPassword").value;
        const confirmacao = document.getElementById("createPasswordConfirm").value;
        const erroSlug = validarSlug(slug);

        let erro = null;
        if (!nome) {
            erro = "Informe o nome da equipe ou projeto.";
        } else if (nome.length > 80) {
            erro = "O nome deve ter no máximo 80 caracteres.";
        } else if (erroSlug) {
            erro = erroSlug;
        } else if (password && password.length < 8) {
            erro = "A senha deve ter ao menos 8 caracteres.";
        } else if (password !== confirmacao) {
            erro = "As senhas não coincidem.";
        }

        if (erro) {
            showError(erro);
            return false;
        }

        const btn = document.querySelector("#createForm button[type=submit]");
        creating = true;
        if (btn) { btn.disabled = true; btn.textContent = "Criando..."; }

        const form = new FormData();
        form.append("name", nome);
        form.append("slug", slug);
        if (password) { form.append("password", password); }

        try {
            const r = await fetch("/api/workspace", { method: "POST", body: form });
            let data = null;
            try {
                data = await r.json();
            } catch (errLeitura) {
                data = null;
            }
            if (!r.ok || (data && data.erro)) {
                showError((data && data.erro) || "Erro ao criar workspace.");
                if (r.status === 409) {
                    statusSlug("Este link já está em uso. Escolha outro.", "bad");
                    if (slugInput) { slugInput.focus(); }
                }
            } else if (data && data.slug) {
                mostrarSucesso(data);
            } else {
                showError("Erro ao criar workspace.");
            }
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
        if (createForm) {
            createForm.addEventListener("submit", criarWorkspace);
            document.getElementById("nome").addEventListener("input", aoDigitarNome);
            document.getElementById("createSlug").addEventListener("input", aoDigitarSlug);
        }
        const accessForm = document.getElementById("accessForm");
        if (accessForm) { accessForm.addEventListener("submit", acessarWorkspace); }
        const btnCopy = document.getElementById("successCopy");
        if (btnCopy) { btnCopy.addEventListener("click", copiarLinkSucesso); }
        const btnAnother = document.getElementById("successAnother");
        if (btnAnother) { btnAnother.addEventListener("click", criarOutroWorkspace); }
    });
})();
