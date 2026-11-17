function esc(s) {
    if (s === null || s === undefined) {
        return "";
    }
    return String(s)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

async function fetchJSON(url, options) {
    const response = await fetch(url, Object.assign({ credentials: "same-origin" }, options || {}));
    let data = null;
    try {
        data = await response.json();
    } catch (e) {
        data = null;
    }
    if (!response.ok) {
        const erro = (data && data.erro) || ("Erro " + response.status);
        throw new Error(erro);
    }
    return data;
}

function confirmarAcao(mensagem, aoConfirmar) {
    let dialog = document.getElementById("confirmDialog");
    if (!dialog) {
        dialog = document.createElement("dialog");
        dialog.id = "confirmDialog";
        dialog.className = "confirm-dialog";
        dialog.innerHTML =
            '<form method="dialog" class="confirm-card">' +
            '<p id="confirmMsg"></p>' +
            '<div class="confirm-actions">' +
            '<button class="btn" id="confirmCancel" type="submit" value="cancel">Cancelar</button>' +
            '<button class="btn btn-danger" id="confirmOk" type="submit" value="ok">Confirmar</button>' +
            '</div></form>';
        document.body.appendChild(dialog);
        dialog.addEventListener("close", function () {
            if (dialog.returnValue === "ok" && typeof dialog._aoConfirmar === "function") {
                const acao = dialog._aoConfirmar;
                dialog._aoConfirmar = null;
                acao();
            }
        });
    }

    document.getElementById("confirmMsg").textContent = mensagem;
    dialog._aoConfirmar = aoConfirmar;
    dialog.returnValue = "";
    if (typeof dialog.showModal === "function") {
        dialog.showModal();
    } else {
        dialog.setAttribute("open", "");
    }
    const btnCancel = document.getElementById("confirmCancel");
    if (btnCancel) {
        btnCancel.focus();
    }
}

function toast(mensagem, erro) {
    let el = document.getElementById("toast");
    if (!el) {
        el = document.createElement("div");
        el.id = "toast";
        el.className = "toast";
        el.setAttribute("role", "status");
        el.setAttribute("aria-live", "polite");
        document.body.appendChild(el);
    }

    el.textContent = "";
    const texto = document.createElement("span");
    texto.textContent = mensagem;
    el.appendChild(texto);
    el.className = "toast show" + (erro ? " err" : "");

    clearTimeout(toast._timer);
    if (erro) {
        const fechar = document.createElement("button");
        fechar.type = "button";
        fechar.className = "toast-close";
        fechar.setAttribute("aria-label", "Fechar aviso");
        fechar.textContent = "×";
        fechar.addEventListener("click", function () {
            el.className = "toast";
        });
        el.appendChild(fechar);
    } else {
        toast._timer = setTimeout(function () {
            el.className = "toast";
        }, 4000);
    }
}

const SLUG_MAX_LEN = 40;

function slugify(text) {
    return String(text || "").toString().toLowerCase().trim()
        .normalize("NFD").replace(/[\u0300-\u036f]/g, "")
        .replace(/[^\w\s-]/g, "")
        .replace(/[\s_-]+/g, "-")
        .replace(/^-+|-+$/g, "")
        .slice(0, SLUG_MAX_LEN)
        .replace(/-+$/g, "");
}