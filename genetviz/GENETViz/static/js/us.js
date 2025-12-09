function us(relations, relation_types, entity_color_scale, graph_entities, div_id, text_reader, emptyCanvas){
    var _self = this;
    _self.graph_entities = graph_entities;
    _self.entity_color_scale = entity_color_scale;
    _self.text_reader = text_reader;
    _self.emptyCanvas = emptyCanvas;
    _self.vr = {};
    var n = 10;
    var rk = Object.keys(relation_types);
    relations = relations.filter(r=>rk.includes(r['relation']));
    d3.select(`#${div_id}`).selectAll("*").remove();
    var groupLookup = d3.group(relations, d=>_self.graph_entities[parseInt(d.entity1_id)]['entity'], d=>_self.graph_entities[parseInt(d.entity2_id)]['entity'], d=>d.relation);

    const entity_rel_comb_counts = {};
    const entity_comb_counts = {};
    const entity1_counts = {};
    const entity2_counts = {};

    groupLookup.forEach((level3Map, key1) => { 
        level3Map.forEach((level2Map, key2) => {
            const key = `${key1}-${key2}`;
            var len = level2Map.values().map((d,i)=>d.length).reduce((accumulator, currentValue) => accumulator + currentValue, 0);
            entity_comb_counts[key] = len;
            entity1_counts[key1] = (entity1_counts[key1] || 0) + len;
            entity2_counts[key2] = (entity2_counts[key2] || 0) + len;
            level2Map.forEach((items, key3) => {
                const key = `${key1}-${key2}-${key3}`;
                entity_rel_comb_counts[key] = items.length;
            });
        });
    });

    var topRows = Object.keys(entity1_counts).sort((a,b)=>entity1_counts[b]-entity1_counts[a]).slice(0, n);
    var topCols = Object.keys(entity2_counts).sort((a,b)=>entity2_counts[b]-entity2_counts[a]).slice(0, n);
    const margin = {top: 100, bottom:50, left: 250, right: 50};

    var windowWidth = window.innerWidth || document.documentElement.clientWidth || document.body.clientWidth;
    windowWidth = windowWidth*.6;

    var windowHeight = window.innerHeight || document.documentElement.clientHeight || document.body.clientHeight;
    windowHeight = windowHeight*.35;

    var width = windowWidth - margin.left - margin.right;
    var height = windowHeight - margin.top - margin.bottom;

    var svg = d3.select(`#${div_id}`)
        .append("svg")
            .attr("width", windowWidth)
            .attr("height", windowHeight)
        .append("g")
            .attr("transform", `translate(${margin.left}, ${margin.top})`);
    
    _self.bgrect = svg.append("rect")
        .attr("transform", `translate(${-margin.left}, ${-margin.top})`)
        .attr("width", windowWidth)
        .attr("height", windowHeight)
        .style("opacity", 0)
        .on("click", ()=>{
            d3.selectAll(".voroniG").remove();
            d3.selectAll(".voroniPath").remove();
            d3.selectAll(".voroniText").remove();
            _self.emptyCanvas();
            resetPopup();
        });
    var row_step_threshold = 20;
    var rowScale = d3.scalePoint().domain(topRows).range([0, height]).padding(1);
    if (rowScale.step()/2 < row_step_threshold){
        windowHeight = windowHeight * (row_step_threshold*2/rowScale.step());
        height = windowHeight - margin.top - margin.bottom;
        d3.select(`#${div_id}`).select("svg").attr("height", windowHeight);
        _self.bgrect.attr("height", windowHeight);
        rowScale.range([0, height]).padding(1);
        d3.select(`#${div_id}`).style("overflow-y", "scroll");
    }else{
        d3.select(`#${div_id}`).style("overflow-y", "hidden")
    }

    var col_step_threshold = 60;
    var colScale = d3.scalePoint().domain(topCols).range([0, width]).padding(1);
    if (colScale.step()/2 < col_step_threshold){
        windowWidth = windowWidth * (col_step_threshold*2/colScale.step());
        width = windowWidth - margin.left - margin.right;
        d3.select(`#${div_id}`).select("svg").attr("width", windowWidth);
        _self.bgrect.attr("width", windowWidth);
        colScale.range([0, width]).padding(1);
        d3.select(`#${div_id}`).style("overflow-x", "scroll");
    }else{
        d3.select(`#${div_id}`).style("overflow-x", "hidden")
    }

    var rScale = d3.scalePow([0, d3.max(Object.values(entity_comb_counts))], [0, d3.min([rowScale.step()/2, colScale.step()/2])]).exponent(.5);

    var initialData = Object.keys(entity_comb_counts).filter(key=>(colScale.domain().indexOf(key.split('-')[1])>=0)&&(rowScale.domain().indexOf(key.split('-')[0])>=0));
    
    svg.selectAll("circle.us")
        .data(initialData)
    .join('circle')
        .attr("class", "us")
        .attr("cx", d=>colScale(d.split('-')[1]))
        .attr("cy", d=>rowScale(d.split('-')[0]))
        .attr("r", d=>rScale(entity_comb_counts[d]))
        .style("opacity", .5)
        .style("cursor", "pointer")
        .on("click", function(event, d){
            var pn = this.parentNode;
            var relationObject = Object.fromEntries(groupLookup.get(d.split('-')[0]).get(d.split('-')[1]));
            relationCountObject = {};
            for (const key in relationObject) {
                relationCountObject[key] = relationObject[key].length;
            }
            _self.vr[d] = new vr(pn, relationCountObject, [colScale(d.split('-')[1]), rowScale(d.split('-')[0])], d=>"#E3E3E3", {'vis':'us', 'text_reader': _self.text_reader, 'text_data': relationObject}, _self.emptyCanvas);
        })
    
    _self.rowAxis = svg.append("g")
        .call(d3.axisLeft(rowScale));

    _self.rowAxis.selectAll(".tick text")
        .call(wrapAndCenterText, 30, 1.1, "row")

    _self.rowAxis.selectAll(".tick")
        .each(function(d) {
            const tick = d3.select(this);
            const text = tick.select("text");
            const textWidth = text.node().getBBox().width*1.1;

            tick.append("rect")
            .attr("x", -textWidth-10)
            .attr("y", text.node().getBBox().y)
            .attr("width", textWidth + 10)
            .attr("height", text.node().getBBox().height)
            .style("fill", _self.entity_color_scale(getSubstringAfterFirstSpace(d.trim())))
            .lower();

            text.style("fill", getContrastColor(_self.entity_color_scale(getSubstringAfterFirstSpace(d.trim()))));
            text.raise();
        });
        
    
    _self.colAxis = svg.append("g")
        .call(d3.axisTop(colScale));
    
    _self.colAxis.selectAll(".tick text")
        .call(wrapAndCenterText, 20, 1.1, "col")

    _self.colAxis.selectAll(".tick")
        .each(function(d) {
            const tick = d3.select(this);
            const text = tick.select("text");
            const textWidth = text.node().getBBox().width*1.1;
            tick.append("rect")
            .attr("x", -textWidth/2-5)
            .attr("y", text.node().getBBox().y)
            .attr("width", textWidth + 10)
            .attr("height", text.node().getBBox().height)
            .style("fill", _self.entity_color_scale(getSubstringAfterFirstSpace(d.trim())))
            .lower();

            text.style("fill", getContrastColor(_self.entity_color_scale(getSubstringAfterFirstSpace(d.trim()))));
            text.raise();
        });
}