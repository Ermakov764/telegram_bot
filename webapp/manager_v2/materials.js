(() => {
  const token = location.pathname.split("/").pop();
  const form = document.getElementById("upload");
  const status = document.getElementById("status");
  let operationId = crypto.randomUUID();
  function show(data) {
    document.getElementById("title").textContent = `${data.number} · ${data.title}`;
    document.getElementById("list").replaceChildren(...data.files.map(file => {
      const item = document.createElement("div");
      const label = document.createElement("p");
      label.textContent = `${file.name} — ${{new:"На проверке", accepted:"Одобрен", excluded:"Требует замены"}[file.status] || file.status}${file.reason ? ". " + file.reason : ""}`;
      item.append(label);
      if (file.id) {
        const link = document.createElement("a");
        link.href = `/api/materials/${encodeURIComponent(token)}/files/${encodeURIComponent(file.id)}/download`;
        link.textContent = "Скачать";
        link.rel = "noopener";
        item.append(link);
      }
      return item;
    }));
  }
  async function request(options) {
    const response = await fetch(`/api/materials/${encodeURIComponent(token)}`, {...options, cache:"no-store", referrerPolicy:"no-referrer"});
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Не удалось загрузить материалы");
    show(data);
  }
  form.onchange = () => {operationId=crypto.randomUUID();};
  form.onsubmit = async event => {
    event.preventDefault();
    const files = [...document.getElementById("files").files];
    if (files.length > 10 || files.some(file => !file.size || file.size > 20*1024*1024)) {status.textContent="Выберите до 10 непустых файлов размером до 20 МБ каждый";return;}
    const body = new FormData();
    for (const file of files) body.append("files", file);
    body.append("comment", document.getElementById("comment").value);
    body.append("operation_id", operationId);
    const button = form.querySelector("button");
    button.disabled = true;
    status.textContent = "Загрузка…";
    try {await request({method:"POST",body});form.reset();operationId=crypto.randomUUID();status.textContent="Материалы переданы менеджеру";}
    catch (error) {status.textContent=error.message;}
    finally {button.disabled=false;}
  };
  request().catch(error => {status.textContent=error.message;form.hidden=true;});
})();
