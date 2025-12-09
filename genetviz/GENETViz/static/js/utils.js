function createDropdownMenu(menuObject, containerId) {
    const container = document.getElementById(containerId);
    if (!container) return;
    const big_li = document.createElement('li');
    big_li.classList.add('dropdown');
    big_li.classList.add('nav-item');
    const big_span = document.createElement('span');
    big_span.classList.add('menu-btn');
    big_span.classList.add('dropdown-toggle');
    big_span.textContent = 'Dataset';
    const big_ul = document.createElement('ul');
    Object.entries(menuObject).forEach(([menuTitle, submenuItems]) => {
      const li = document.createElement('li');
      li.classList.add('has-sub');

      const aitem = document.createElement('a');
      aitem.textContent = menuTitle;
      aitem.setAttribute('href', '#')
      li.appendChild(aitem);

      const ul = document.createElement('ul');
      submenuItems.forEach(item => {
        const subLi = document.createElement('li');
        const link = document.createElement('a');
        link.href = '#';
        link.textContent = item;
        link.classList.add('choice');
        link.dataset.value = `${menuTitle}: ${item}`;
        subLi.appendChild(link);
        ul.appendChild(subLi);
      });

      li.appendChild(ul);
      big_ul.appendChild(li);
    });
    big_li.appendChild(big_span);
    big_li.appendChild(big_ul);
    container.appendChild(big_li);

  }


async function loadFiles(dataset, version, callback, llm_service) {
  const response = await fetch(`/api/files/${dataset}/${version}`);
  const data = await response.json();
  console.log(`Files for ${dataset} ${version}:`, data);
  callback(data["graph"], data["graph_entities"], data["graph_relations"], llm_service)
}

function resetViews(class_array){

  class_array.forEach(className => {
    document.querySelectorAll(`#${className}`).forEach(el => {
        while (el.firstChild) {
            el.removeChild(el.firstChild);
        }
        el.removeAttribute('style');
    });
  });

}

async function callOllama(promptText, callback_object) {
  const response = await fetch(API_CONFIG["ollama"]["API_END_POINT"], {
      method: 'POST',
      headers: {
          'Content-Type': 'application/json'
      },
      body: JSON.stringify({
          model: API_CONFIG["ollama"]["MODEL"],
          prompt: promptText,
          stream: false
      })
  });
  const result = await response.json();
  callback_object['fn'](result.response, callback_object['keywords'], callback_object['types']);
}

async function callRits(promptText, callback_object) {
  try {
    const response = await fetch(API_CONFIG['rits']['API_END_POINT'], {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${API_CONFIG["rits"]["API_KEY"]}`,
      },
      body: JSON.stringify({
        model: 'rits/meta-llama/llama-3-3-70b-instruct',
        messages: [{ role: 'user', 'content': promptText }],
      }),
    });

    if (!response.ok) {
      throw new Error(`HTTP error! status: ${response.status}`);
    }

    const data = await response.json();
    const text = data?.choices?.[0]?.message?.content;

    console.log('API call successful! Response:', text);
    callback_object['fn'](text, callback_object['keywords'], callback_object['types']);

  } catch (error) {
    console.error('API call failed:', error);
    throw error;
  }
}
