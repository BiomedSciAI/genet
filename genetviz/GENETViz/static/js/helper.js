function popup(text_object, coord, bcolor, cscale) {
    var _self = this;
    var cscale = cscale || function(d){return "#accbee"};
    const windowWidth = window.innerWidth || document.documentElement.clientWidth || document.body.clientWidth;
    const windowHeight = window.innerHeight || document.documentElement.clientHeight || document.body.clientHeight;
    var bcolor = bcolor || "#efedf5";
    var text_array = [];
    coord = coord.map(d=>d+10);

    for (const key in text_object){
      var text = key + ": " + text_object[key];
      text_array.push(text);
    }

    d3.selectAll("div.tooltip").remove();

    _self.tooltip = d3.select("body").append("div")
                        .attr("id", "popup_tooltip")
                        .attr("class", "tooltip")
                        .style("opacity", 0)
                        .style("text-align", "left")
                        .style("position", "absolute")
                        .style("padding", "2px")
                        .style("background", "#accbee")
                        .style("border-radius", "8px")
                        .style("border-color", bcolor)
                        .style("border-width", "2px")
                        .style("border-style", "solid")
                        .style("pointer-events", "none");

    _self.tooltip.selectAll("div.popup_text")
                        .data(text_array)
                      .join("div")
                        .attr("class", "popup_text")
                        .style("background",d=>cscale(getSubstringAfterFirstSpace(d.trim().split(":")[0].trim())))
                        .style("color", d=>getContrastColor(cscale(getSubstringAfterFirstSpace(d.trim().split(":")[0].trim()))))
                        .html(function(d){
                          return d;
                        })

    _self.tooltip.transition()
         .duration(200)
         .style("opacity", 1);

    var element_width = document.getElementById('popup_tooltip').getBoundingClientRect().width;
    var element_height = document.getElementById('popup_tooltip').getBoundingClientRect().height;

    if(coord[0] > windowWidth - (element_width)){
      coord[0] = coord[0] - element_width - 5;
    } else{
      coord[0] = coord[0] + 5;
    }

    if(coord[1] > windowHeight - (element_height)){
      coord[1] = coord[1] - element_height - 5;
    } else{
      coord[1] = coord[1] + 5;
    }

    _self.tooltip
         .style("left", (coord[0]) + "px")
         .style("top", (coord[1]) + "px");

};

function getRandomElements(array, count) {
  const shuffledArray = array.slice();

  for (let i = shuffledArray.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [shuffledArray[i], shuffledArray[j]] = [shuffledArray[j], shuffledArray[i]];
  }

  return shuffledArray.slice(0, count);
}

function rankAttributes(data, lookup, attr0, attr1, attr2) {
  const attribute = attr0 || 'entity';
  const attribute1 = attr1 || 'entity1_id';
  const attribute2 = attr2 || 'entity2_id';
  const categoryCounts = {};

  for (const item of data) {
    if (item[attribute1]) {
      etype = getSubstringAfterFirstSpace(lookup[item[attribute1]][attribute]);
      categoryCounts[etype] = (categoryCounts[etype] || 0) + 1;
    }
    if (item[attribute2]) {
      etype = getSubstringAfterFirstSpace(lookup[item[attribute2]][attribute]);
      categoryCounts[etype] = (categoryCounts[etype] || 0) + 1;
    }
    if(item[attribute1]==item[attribute2]){
      etype = getSubstringAfterFirstSpace(lookup[item[attribute2]][attribute]);
      categoryCounts[etype] = categoryCounts[etype] - 1;
    }
  }

  function sortByFrequency(counts) {
    const sortedCategories = Object.entries(counts).sort(([, countA], [, countB]) => countB - countA);
    return sortedCategories.map(([category, count]) => ({ category, count }));
  }

  const rankedList = sortByFrequency(categoryCounts);

  return {rankedList, categoryCounts};
}

function getSubstringAfterFirstSpace(str) {
  const indexOfFirstSpace = str.indexOf(' ');
  if (indexOfFirstSpace === -1) {
    return '';
  }
  return str.substring(indexOfFirstSpace + 1);
}

function getSubstringBeforeFirstSpace(str) {
  const indexOfFirstSpace = str.indexOf(' ');
  if (indexOfFirstSpace === -1) {
    return '';
  }
  return str.substring(0, indexOfFirstSpace);
}

function getContrastColor(hexcolor) {
  hexcolor = hexcolor.replace("#", "");
  const r = parseInt(hexcolor.substring(0, 2), 16);
  const g = parseInt(hexcolor.substring(2, 4), 16);
  const b = parseInt(hexcolor.substring(4, 6), 16);
  const luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
  return luminance > 0.5 ? "#000000" : "#FFFFFF";
}

function getUniqueValues(arr, key) {
  return [...new Set(arr.map(item => item[key]))];
}

function filterObject(obj, condition) {
  for (const key in obj) {
    if (condition(key, obj[key])) {
      delete obj[key];
    }
  }
  return obj;
}

function highlightWordsInPost(text, keywords, types) {
  let highlightedText = text;

  for (const word in keywords) {
    const color = keywords[word];
    const type = types[word];
    var escapedWord = word.replace(/[\\.*+?^${}()|[\]\/]/g, '\\$&');
    const dashRegex = '[-–—‒‑‐]?';
    var regex = new RegExp(
        `[\p{L}\p{N}\p{P}\p{S}]*?` + 
        word.split('').join(dashRegex) + 
        `[\p{L}\p{N}\p{P}\p{S}]*?`, 
        'giu'
      );
    try{
      regex = new RegExp(
        `[\p{L}\p{N}\p{P}\p{S}]*?` + 
        escapedWord.split('').join(dashRegex) + 
        `[\p{L}\p{N}\p{P}\p{S}]*?`, 
        'giu'
      );
    }catch(error){
      
    }finally{
      highlightedText = highlightedText.replace(regex, `<span entity_type="${type}" style="cursor: pointer; background-color: ${color}; padding: 2px 4px; border-radius: 3px; color: ${getContrastColor(color)}">${word}</span>`);
      return highlightedText;
    }
  }
}

function generateD3ColorScaleFromArrayOfObjects(array, attribute, topn){
  var defaultOpt = ["gene", "protein", "disease"];
  var counts = {};
  array.forEach(item=>{
      var value = item[attribute] || "";
      var key = getSubstringAfterFirstSpace(value).trim().toLowerCase();
      counts[key] = (counts[key] || {"count": 0})
      counts[key]['count'] += 1;
  });
  defaultOpt = defaultOpt.filter(item=>counts[item]);
  const N = topn || Object.keys(counts).length;
  const topN = Object.entries(counts)
  .sort((a, b) => b[1]["count"] - a[1]["count"])
  .slice(0, N)
  .reduce((result, [key, value]) => { 
  result[key] = value; 
  return result;
  }, {});
  var topN_entity_types = Object.keys(topN).sort((a,b)=>topN[b]["count"] - topN[a]["count"]);
  topN_entity_types = [...defaultOpt, ...topN_entity_types].slice(0, -3)
  var color_scale = d3.scaleOrdinal(d3.schemeObservable10).domain(topN_entity_types);
  return color_scale;
}

function createBubbleWithSelectOptions(entity) {
  const bubble = $("<div>").addClass("er-bubble");
  bubble.text(entity.entity);

  const typeSelect = $("<select>");
  ["gene", "disease", "protein"].forEach(type => {
    const option = $("<option>").text(type);
    if (type === getSubstringAfterFirstSpace(entity.entity)) {
      option.attr("selected", "selected");
    }
    typeSelect.append(option);
  });

  bubble.append(typeSelect);
  $("#er-bubbles").append(bubble);
  bubbles.push({ name: entity.entity, type: getSubstringAfterFirstSpace(entity.entity) });

  typeSelect.change(function(){
    bubbles = [];
    $("#er-bubbles").children().each(function(index){
      bubbles.push({name: $(this).clone().children().remove().end().text(), type: $(this).find('select').val()});
    });
    triggerSearch(bubbles);
  });

  triggerSearch(bubbles);
}

function addButtonsForRsIds(text, callback) {
  const rsIdPattern = /rs\d+/g;
  return text.replace(rsIdPattern, (match) => {
      const searchUrl = `https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=snp&id=${encodeURIComponent(match.substring(2))}&rettype=xml`
      return `<span style="cursor: pointer; background-color: black; padding: 2px 4px; border-radius: 3px; color: white; id="snp-${encodeURIComponent(match)}" class="snp-search-button" value="${searchUrl}">${match}</span>`;
  });
}

function parseVariantStringInXML(variantString) {
  const parts = variantString.split(":");
  if (parts.length < 2) {
    return null;
  }

  const chromosomeNumber = parseInt(parts[0]);
  const position = parseInt(parts[1]);

  return {
    chrom: `chr${chromosomeNumber}`,
    pos: position,
  };
}

function parseVariantString(variantString) {
  const parts = variantString.split(":");
  if (parts.length < 2) {
    return null;
  }

  const chromosomeVersion = parts[0];
  const positionString = parts[1];

  const match = chromosomeVersion.match(/NC_(\d+)\.(\d+)/);
  if (!match) {
    return null;
  }

  const chromosomeNumber = parseInt(match[1]);
  const chromosomeVersionNumber = parseInt(match[2]);

  const position = parseInt(positionString);
  if (isNaN(position)) {
    return null;
  }

  return {
    chrom: `chr${chromosomeNumber}`,
    pos: position,
  };
}

function resetPopup(){
  d3.select("#popup-vis")
    .style("display", "none")
    .select("*").remove();
}

async function proteinVisualization(div_id, pdb_id){
  const stage = new NGL.Stage(document.getElementById(div_id), { backgroundColor: 'white' });
  const pdbUrl = 'https://files.rcsb.org/download/' + (pdb_id.toLocaleLowerCase()) + '.pdb';
  const structureComponent = await stage.loadFile(pdbUrl, { defaultRepresentation: true });
  structureComponent.removeAllRepresentations();
  structureComponent.addRepresentation('cartoon', { color: 'bfactor' });
}

async function moleculeVisualization(div_id, smiles){

  if (!window.RDKit) {
    window.RDKit = await window.initRDKitModule();
  }
  const RDKitModule = window.RDKit;
  const mol = RDKitModule.get_mol(smiles);
  const width = document.getElementById(div_id).clientWidth;
  const height = document.getElementById(div_id).clientHeight;
  d3.select(`#${div_id}`).append("canvas")
    .attr("id", "smiles-canvas")
    .attr("width", width)
    .attr("height", height);
  const canvas = document.getElementById('smiles-canvas')
  mol.draw_to_canvas(canvas, width, height);
}

function selectRepresentativeEntities(entityCounts, threshold = 0.75) {
  const totalCount = Object.values(entityCounts).reduce((sum, count) => sum + count, 0);
  const entityProportions = {};
  for (const entity in entityCounts) {
    entityProportions[entity] = entityCounts[entity] / totalCount;
  }

  const sortedEntities = Object.entries(entityProportions).sort(([, propA], [, propB]) => propB - propA);
  const selectedEntities = [];
  let cumulativeProportion = 0;

  for (const [entity, proportion] of sortedEntities) {
    selectedEntities.push({ entity: entity, proportion: proportion });
    cumulativeProportion += proportion;
    if (cumulativeProportion >= threshold || selectedEntities.length == 3) {
      break;
    }
  }
  selectedEntities.forEach(function(d){
    d['size'] = selectedEntities.length;
  })
  return selectedEntities;
}

function getIntersection(arr1, arr2) {
  return arr1.filter(element => arr2.includes(element));
}

function wrapAndCenterText(text, charLimit = 30, lineHeight = 1.1, roworcol='row') {
  text.each(function() {
    const textElem = d3.select(this);
    const words = textElem.text().split(/\s+/);
    const lines = [];
    let currentLine = [];

    for (let i = 0; i < words.length; i++) {
      const word = words[i];
      const testLine = [...currentLine, word].join(" ");
      if (testLine.length > charLimit && currentLine.length > 0) {
        lines.push(currentLine.join(" "));
        currentLine = [word];
      } else {
        currentLine.push(word);
      }
    }
    if (currentLine.length > 0) lines.push(currentLine.join(" "));

    textElem.text(null);

    const totalLines = lines.length;
    if(roworcol =='row'){
      const startOffset = -((totalLines - 1) / 2) * lineHeight;

      var dy=0;
      lines.forEach((line, i) => {
        if(i>0){
          dy=lineHeight;
        }
        textElem.append("tspan")
          .text(line)
          .attr("x", -5)
          .attr("dy", `${dy}em`);
      });

      textElem
        .attr("y", `${startOffset}em`)
        .style("dominant-baseline", "middle");

    }else if(roworcol=='col'){
      const startOffset = -(totalLines-.5) * lineHeight;

      var dy=0;
      lines.forEach((line, i) => {
        if(i>0){
          dy=lineHeight;
        }
        textElem.append("tspan")
          .text(line)
          .attr("x", 0)
          .attr("dy", `${dy}em`);
      });
      textElem
        .attr("y", `${startOffset}em`)
        .style("text-anchor", "middle")
        .style("dominant-baseline", "baseline");

    }
  });
}


function showError() {
  const alertBox = document.getElementById('errorAlert');
  alertBox.classList.remove('d-none');
}



function isObjectEmpty(obj) {
  if (typeof obj !== 'object' || obj === null) {
    return false;
  }
  return Object.keys(obj).length === 0;
}
