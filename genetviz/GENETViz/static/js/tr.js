function tr(entities, relations, color_scale, container_id, llm_service){
    var _self = this;
    _self.color_scale = color_scale;
    _self.entities = entities;
    _self.relations = relations;
    _self.text_container = d3.select(`#${container_id}`);
    _self.llm_service = llm_service;
}

tr.prototype.updatePosts = function(posts){
    var _self = this;
    _self.text_container.selectAll("*").remove();
    _self.post = _self.text_container.selectAll("div.post")
        .data(posts)
    .join("div")
        .attr("class", "post");
    _self.post.append("div")
        .attr("class", "post-text")
        .html(function(d){
            var keywords = {};
            var types = {};
            keywords[getSubstringBeforeFirstSpace(_self.entities[d.entity1_id]["entity"])] = _self.color_scale(getSubstringAfterFirstSpace(_self.entities[d.entity1_id]["entity"]));
            keywords[getSubstringBeforeFirstSpace(_self.entities[d.entity2_id]["entity"])] = _self.color_scale(getSubstringAfterFirstSpace(_self.entities[d.entity2_id]["entity"]));
            types[getSubstringBeforeFirstSpace(_self.entities[d.entity1_id]["entity"])] = getSubstringAfterFirstSpace(_self.entities[d.entity1_id]["entity"]);
            types[getSubstringBeforeFirstSpace(_self.entities[d.entity2_id]["entity"])] = getSubstringAfterFirstSpace(_self.entities[d.entity2_id]["entity"])
            keywords[d.relation] = "#D1D100";
            var text = highlightWordsInPost(d.text, keywords, types);
            text = addButtonsForRsIds(text, _self.fetchInfoByRsId);
            return text;
        });
    
    $('.snp-search-button').on("click", function(event){
        var value = $(this).attr("value");
        console.log(value);
        resetPopup();
        _self.fetchInfoByRsId(value);
    })

    $('[entity_type="protein"]').on("click", function(event){
        var value = $(this).text();
        console.log(value);
        _self.fetchProteinByName(value);
    })

    $('[entity_type="molecule"]').on("click", function(event){
        var value = $(this).text();
        console.log(value);
        _self.fetchMoleculeByName(value);
    })
        
    _self.post.append("a")
        .attr("href", d=>{
            const doc_val = d?.doc_id ?? d?.doi;
            if('doc_id' in d){
                return `https://pmc.ncbi.nlm.nih.gov/articles/PMC${doc_val}`
            }else if('doi' in d){
                return `https://doi.org/${doc_val}`;
            }else{
                return null;
            }
        })
        .attr("target", "_blank")
        .html("Go to Paper");
    
    _self.askLLM(posts);
}

tr.prototype.fetchMoleculeByName = async function(molecule_name){
    var _self = this;
    // autocomplete search
    var search_results = await fetch(`https://pubchem.ncbi.nlm.nih.gov/rest/autocomplete/compound/${molecule_name}/json?limit=6`);
    var search_results_json = await search_results.json();
    fetch(`https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/${search_results_json.dictionary_terms.compound[0]}/property/SMILES/json`)
        .then(response => {
            if (!response.ok) {
            throw new Error('Network response was not ok');
            }
            return response.json();
        })
        .then(data => {
            resetPopup();
            var smiles = data.PropertyTable.Properties[0]["SMILES"];
            d3.select('#popup-vis')
            .attr("class", "popup-full")
            .style("display", "flex")
            .insert("div", ":first-child")
            .attr("id", "molecule-vis")
            .style("border", "1px solid black")
            .style("width", "100%")
            .style("height", "100%");

            moleculeVisualization('molecule-vis', smiles);

            console.log('Success:', data);
        })
    .catch(error => {
        console.error('Error:', error);
    });
}

tr.prototype.fetchProteinByName = async function(protein_name){
    var _self = this;
    var json_input = {
        "query": {
          "type": "terminal",
          "service": "full_text",
          "parameters": {
            "value": protein_name
          }
        },
        "return_type": "entry"
    };

    fetch('https://search.rcsb.org/rcsbsearch/v2/query?json=' + encodeURIComponent(JSON.stringify(json_input))).then(response => {
        if (!response.ok) {
          throw new Error('Network response was not ok');
        }
        return response.json();
    })
    .then(data => {
        resetPopup();
        var first_pdb = data.result_set[0].identifier;
        d3.select('#popup-vis')
        .attr("class", "popup-full")
        .style("display", "flex")
        .insert("div", ":first-child")
        .attr("id", "protein-vis")
        .style("border", "1px solid black")
        .style("width", "100%")
        .style("height", "100%");

        proteinVisualization('protein-vis', first_pdb);

        console.log('Success:', data);
    })
    .catch(error => {
        console.error('Error:', error);
    });
}

tr.prototype.fetchInfoByRsId = async function(url_rs_id){
    var _self = this;
    var data = await fetch(url_rs_id).then((response) => {
        if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`);
        }
        return response.text()
    })
    .then((xmlString) => {
        console.log('API call successful! Response:', xmlString);
        resetPopup();
        const parser = new DOMParser();
        const xmlDoc = parser.parseFromString(xmlString, 'text/xml');
        const elementName = xmlDoc.getElementsByTagName('CHRPOS')[0];
        json_output = parseVariantStringInXML(elementName.textContent);
        _self.genomeVis(json_output);
        return data;
    })
    .catch((error) => {
        console.error('API call failed:', error);
        throw error;
    });
    
}

tr.prototype.genomeVis = async function(json_output){
    var _self = this;
    json_spec = {
        "genome": { "name": "hg38" },
        "data": {
          "values": [
            json_output
          ]
        },
        "mark": "point",
        "encoding": {
          "x": {
            "chrom": "chrom",
            "pos": "pos",
            "type": "locus"
          }
        }
    }

    d3.select('#popup-vis')
        .attr("class", "popup-condensed")
        .style("display", "flex")
        .insert("div", ":first-child")
        .style("border", "1px solid black")
        .attr("id", "genome-browser");

    var igvDiv = document.getElementById("genome-browser");
    var options =
        {
            genome: "hg38",
            locus: `${json_output["chrom"]}:${json_output["pos"]}`,
            tracks: [
                {
                    "name": "HG00103",
                    "url": "https://s3.amazonaws.com/1000genomes/data/HG00103/alignment/HG00103.alt_bwamem_GRCh38DH.20150718.GBR.low_coverage.cram",
                    "indexURL": "https://s3.amazonaws.com/1000genomes/data/HG00103/alignment/HG00103.alt_bwamem_GRCh38DH.20150718.GBR.low_coverage.cram.crai",
                    "format": "cram",
                    height: 100,
                    displayMode: 'COLLAPSED'
                }
            ]
        };

    const browser = await igv.createBrowser(igvDiv, options)
            .then(function (browser) {
                console.log("Created IGV browser");
            });

    // genomeSpyEmbed.embed(igvDiv, json_spec, {});


}

tr.prototype.askLLM = function(posts){
    var _self = this;
    var ent1_rel_ent2 = [...new Set(posts.map(item => "the " + item.relation + " relationship between " +  getSubstringBeforeFirstSpace(_self.entities[item.entity1_id]["entity"]) + " and " + getSubstringBeforeFirstSpace(_self.entities[item.entity2_id]["entity"])))];
    var ent1 = [...new Set(posts.map(item => _self.entities[item.entity1_id]["entity"]))];
    var ent2 = [...new Set(posts.map(item => _self.entities[item.entity2_id]["entity"]))];
    var rel = [...new Set(posts.map(item => item.relation))];
    var post_array = posts.map(d=>d.text);
    var combined_posts = post_array.join(" <endoftext> ");
    var content = `Using the statistics and sentences in the attached article excerpts (concatenated using the token <endoftext>), generate a concise summary composed only of short, direct statements that describe the relationships between entities: ${ent1_rel_ent2.join(' AND ')}

    Requirements:

    Output only the summary—do not include any introductory or explanatory phrases.
    Output should be in a single paragraph under three sentences.
    Do not repeat or reference these instructions or rephrased ones.
    Directly mention the entities and relations in the summary: ${ent1_rel_ent2.join(', ')}
    Focus exclusively on summarizing the content with respect to the following entity-relation patterns: ${ent1_rel_ent2.join(' AND ')}.

    Article excerpts: ${combined_posts}`;

    keywords = {};
    types = {};
    ent1.concat(ent2).forEach(function(ent){
        keywords[getSubstringBeforeFirstSpace(ent)] = _self.color_scale(getSubstringAfterFirstSpace(ent));
        types[getSubstringBeforeFirstSpace(ent)] = getSubstringAfterFirstSpace(ent);
    })
    rel.forEach(function(rel){
        keywords[rel] = "#D1D100";
        types[rel] = "relation";
    })
    
    if (_self.llm_service == 'ollama') {
        callOllama(content, {"fn": _self.prependText.bind(_self), "keywords": keywords, "types": types})
    } else {
        callRits(content, {"fn": _self.prependText.bind(_self), "keywords": keywords, "types": types})
    }

}

tr.prototype.prependText = function(text, keywords, types){
    var _self = this;

    var prepended = _self.text_container
        .insert("div", ":first-child")
        .attr("class", "llm-summary-container")
        .style("opacity", 0);

    prepended.append("div")
        .attr("class", "llm-summary-title")
        .text("LLM summarizes as: ");

    prepended.append("div")
        .attr("class", "llm-summary-speech-bubble")
        .html(highlightWordsInPost(text, keywords, types));

    prepended
        .transition()
        .duration(500)
        .style("opacity", 1);
}