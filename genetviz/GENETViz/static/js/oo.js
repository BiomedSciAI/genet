function oo(graph_entities, graph_relations, color_scale, text_reader){
    var _self = this;
    _self.entities_1v1 = [];
    _self.filteredRelations = [];
    var margin = {top: 10, bottom: 10, left: 10, right: 10};
    _self.text_reader = text_reader;
    _self.margin = margin;

    var windowWidth = window.innerWidth || document.documentElement.clientWidth || document.body.clientWidth;
    windowWidth = windowWidth*.5;
    _self.windowWidth = windowWidth;

    var windowHeight = window.innerHeight || document.documentElement.clientHeight || document.body.clientHeight;
    windowHeight = windowHeight *.5;
    _self.windowHeight = windowHeight;

    _self.width = windowWidth - margin.left - margin.right;
    _self.height = windowHeight - margin.top - margin.bottom;
    
    _self.graph_entities = graph_entities;
    _self.graph_relations = graph_relations;
    _self.color_scale = color_scale;

    _self.svg = d3.select(`#oo-vis`)
        .append("svg")
            .attr("width", _self.windowWidth)
            .attr("height", _self.windowHeight)
        .append("g")
            .attr("transform", `translate(${_self.margin.left}, ${_self.margin.top})`);
    
}

oo.prototype.emptyCanvas = function(){
    var _self = this;
    d3.select(`#oo-vis`)
        .style("display", "none");
    _self.svg.selectAll("*").remove();
    _self.entities_1v1 = [];
}

oo.prototype.updateEntities = function(entity_name){
    var _self = this;
    var entity_id = _self.graph_entities.find(item => item['entity'] === entity_name)['entity_id'];
    _self.entities_1v1.push(entity_id);
    if(_self.entities_1v1.length>2){
        _self.entities_1v1.shift();
    }
    if(_self.entities_1v1.length==2){
        _self.findDirectAndTwoHop();
        d3.select(`#oo-vis`)
            .style("display", "flex")
            .style("justify-content", "center")
            .style("align-items", "center");
        if(_self.filteredRelations.length>0){
            _self.drawFixedNL();
        }else{
            _self.drawNoRelation();
        }
    }else{
        d3.select(`#oo-vis`)
        .style("display", "none");
    }
}

oo.prototype.findDirectAndTwoHop = function(){
    var _self = this;
    var [idA, idB] = _self.entities_1v1;
    var rels = _self.graph_relations;

    // 1. Build a quick adjacency map:
    const neighbors = new Map();
    for (const r of rels) {
        const { entity1_id: a, entity2_id: b } = r;
        if (!neighbors.has(a)) neighbors.set(a, new Set());
        if (!neighbors.has(b)) neighbors.set(b, new Set());
        neighbors.get(a).add(b);
        neighbors.get(b).add(a);
    }

    // 2. Collect all relation objects that belong to a 2‑hop path.
    const result = [];
    const addedIds = new Set();

    const addIfNotExists = (r) => {
        const key = `${r.entity1_id}|${r.entity2_id}`;
        if (!addedIds.has(key)) {
            result.push(r);
            addedIds.add(key);
        }
    };

    // 3. Direct link
    for (const r of rels) {
        const { entity1_id: a, entity2_id: b } = r;
        if ((a === idA && b === idB) || (a === idB && b === idA)) {
            addIfNotExists(r);
        }
    }

    // 4. 2‑hop: a -> c -> b
    const neighboursOfA = neighbors.get(idA) || new Set();
    const neighboursOfB = neighbors.get(idB) || new Set();

    for (const mid of neighboursOfA) {
    // Skip if mid is directly the other entity (would be a 1‑hop)
        if (mid === idB) continue;
        // Is mid connected to idB?
        if (neighbors.get(mid)?.has(idB)) {
            // Find the two relation objects that realise a‑mid and mid‑b
            for (const r of rels) {
                const { entity1_id: a, entity2_id: b } = r;
                if ((a === idA && b === mid) || (a === mid && b === idA)) {
                    addIfNotExists(r);
                }
                if ((a === mid && b === idB) || (a === idB && b === mid)) {
                    addIfNotExists(r);
                }
            }
        }
    }

    for (const mid of neighboursOfB) {
        if (mid === idA) continue;
        if (neighbors.get(mid)?.has(idA)) {
            for (const r of rels) {
                const { entity1_id: a, entity2_id: b } = r;
                if ((a === idB && b === mid) || (a === mid && b === idB)) {
                    addIfNotExists(r);
                }
                if ((a === mid && b === idA) || (a === idA && b === mid)) {
                    addIfNotExists(r);
                }
            }
        }
    }
    _self.filteredRelations = result;
}

oo.prototype.drawNoRelation = function(){
    var _self = this;
    _self.svg.selectAll("*").remove();

    _self.bgrect = _self.svg
        .append("rect")
            .attr("width", _self.width)
            .attr("height", _self.height)
            .style("fill", "white")
            .style("stroke", "black")
            .style("stroke-width", 2.5);

    _self.svg.append("text")
        .attr("x", _self.width/2)
        .attr("y", _self.height/2)
        .style("text-anchor", "middle")
        .style("dominant-baseline", "middle")
        .style("font-size", "100%")
        .selectAll("tspan")
        .data([`No direct or 2-hop relations were found between`, `${_self.graph_entities[_self.entities_1v1[0]]["entity"]} & ${_self.graph_entities[_self.entities_1v1[1]]["entity"]}`])
    .join("tspan")
        .attr("x", _self.width / 2)
        .attr("dy", (d, i) => i === 0 ? 0 : "1.2em")
        .text(d => d);

}

oo.prototype.drawFixedNL = function(){
    var _self = this;
    _self.svg.selectAll("*").remove();

    _self.bgrect = _self.svg
        .append("rect")
            .attr("width", _self.width)
            .attr("height", _self.height)
            .style("fill", "white")
            .style("stroke", "black")
            .style("stroke-width", 2.5);

    var data = _self.filteredRelations;

    const pairKey = ({ entity1_id, entity2_id, relation_id }) => {
        const [a, b] = [entity1_id, entity2_id].sort((x, y) => x - y);
        return `${a}:${b}:${relation_id}`;
    };

    const counter = data.reduce((acc, item) => {
        const key = pairKey(item);
        acc[key] = (acc[key] || 0) + 1;
        return acc;
    }, {});
    
    var result = Object.entries(counter).map(([key, count]) => {
        var [entity1_id, entity2_id, relation_id] = key.split(':').map(Number);
        return { entity1_id, entity2_id, relation_id, count };
    });
    data = result;

    const nodeIds = Array.from(new Set(data.flatMap(d => [d.entity1_id, d.entity2_id])));

    const nodes = nodeIds.map(id => ({'id': id, 'clicked': false }));

    var links = data.map(d => ({ source: d.entity1_id, target: d.entity2_id, relation_id: d.relation_id, count: d.count , clicked: false}));
    var strokeScale = d3.scaleLinear().domain(d3.extent(links, d=>d.count)).range([1, 5]);

    const simulation = d3.forceSimulation(nodes)
    .force("link", d3.forceLink(links).id(d => d.id).distance(200))
    .force("charge", d3.forceManyBody().strength(-200))
    .force("center", d3.forceCenter(_self.width / 2, _self.height / 2));

    const link = _self.svg.append("g")
        .selectAll("line")
        .data(links)
    .join("line")
        .style("stroke", "#999")
        .style("stroke-opacity", 0.5)
        .style("stroke-width", d=>strokeScale(d.count))
        .style("cursor", "pointer")
        .on("mouseenter", (event,d)=>{
            console.log(d);
            // popup({_self.graph_entities[d.index]: 0}, [event.pageX, event.pageY], "#D3D3D3")
        })
        .on("mouseleave", (event,d)=>{
            d3.selectAll("div.tooltip").remove();
        })
        .on("contextmenu", function(event, d){
            event.preventDefault();
            d.clicked = !d.clicked;
            if(d.clicked){
                link_label
                    .filter(e=>(d.source.id==e.source.id)&&(d.target.id==e.target.id))
                    .style("display", "block");
            }else{
                link_label
                    .filter(e=>(d.source.id==e.source.id)&&(d.target.id==e.target.id))
                    .style("display", "none");
            }
        })
    
    const node = _self.svg.append("g")
        .selectAll("g.node_g")
        .data(nodes)
    .join("g")
        .attr("class", "node_g")
        .style("cursor", "pointer")
        .on("mouseenter", (event, d)=>{
            // console.log(d);
            var obj = {}
            var entity_name = _self.graph_entities[d.id]['entity'];
            obj[entity_name] = links.filter(e=>(e.source.id==d.id || e.target.id==d.id)).length;
            popup(obj, [event.pageX, event.pageY], "#D3D3D3", _self.color_scale)
            if(_self.entities_1v1.indexOf(d.id) < 0){
                link.style("stroke", e=>(e.source.id==d.id || e.target.id==d.id)? "#FF5C00": "#999");
            }
        })
        .on("mouseleave", (event,d)=>{
            link.style("stroke", "#999");
             d3.selectAll("div.tooltip").remove();
        })
        .on("contextmenu", function(event, d){
            event.preventDefault();
            d.clicked = !d.clicked;
            if(d.clicked){
                d3.select(this)
                    .select("text")
                    .style("display", "block");
            }else{
                d3.select(this)
                    .select("text")
                    .style("display", "none");
            }
        })
        .on("click", (event, d)=>{
            var filtered = links.filter(e=>(e.source.id==d.id || e.target.id==d.id)).map(e=>_self.graph_relations[e.relation_id]);
            _self.text_reader.updatePosts(filtered);
        })
        .call(drag(simulation));

    const link_label = _self.svg.append("g")
        .selectAll("text")
        .data(links)
    .join("text")
        .attr("class", "link_label")
        .style("display", "none")
        .style("text-anchor", "middle")
        .style("dominant-baseline", "middle")
        .style("z-index", 999)
        .text(d=>d.count);

    node.append("circle")
        .style("stroke", "#fff")
        .style("stroke-width", 1.5)
        .style("fill", d=>_self.color_scale(getSubstringAfterFirstSpace(_self.graph_entities[d.id]["entity"])))
        .attr("r", d=>(_self.entities_1v1.indexOf(d.id) >= 0)? 20: 10)
        
    node.append("text")
        .attr("y", d=>(_self.entities_1v1.indexOf(d.id) >= 0)? 20: 10)
        .style("display", "none")
        .style("text-anchor", "middle")
        .style("dominant-baseline", "hanging")
        .text(d=>_self.graph_entities[d.id]["entity"])

    simulation.on("tick", () => {

        link
            .attr("x1", d => d.source.x)
            .attr("y1", d => d.source.y)
            .attr("x2", d => d.target.x)
            .attr("y2", d => d.target.y);

        link_label
            .attr("x", d=>(d.source.x + d.target.x)/2)
            .attr("y", d=>(d.source.y + d.target.y)/2);

        node
            .attr("transform", d=>`translate(${d.x}, ${d.y})`);
    });

    function drag(simulation) {
        return d3.drag()
            .on("start", (event, d) => {
                if (!event.active) simulation.alphaTarget(0.3).restart();
                d.fx = d.x;
                d.fy = d.y;
            })
            .on("drag", (event, d) => {
                d.fx = event.x;
                d.fy = event.y;
            })
            .on("end", (event, d) => {
                if (!event.active) simulation.alphaTarget(0);
                d.fx = null;
                d.fy = null;
        });
    }
}