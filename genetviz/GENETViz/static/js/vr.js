function vr(svg, data, coord, color_scale, context, emptyCanvas){
    var _self = this;
    _self.radius = 120;
    _self.context = context;
    _self.emptyCanvas = emptyCanvas;
    var darray = Object.entries(data).map(([key, value]) => ({ "name": key, "value": value }));
    var svg = d3.select(svg);
    _self.param_n = darray.length;

    const color = color_scale;

    function weightAccessor(d) {
        return d.value;
      }
    var rootNode = d3.hierarchy({'name': 'hier', 'children': darray});
    rootNode.sum(weightAccessor);
    
    var voronoiTreemap = d3.voronoiTreemap().clip(_self.computeCirclePath()); 
    // Circle: _self.computeCirclePath()
    // Square: [[0, 0], [0, height], [width, height], [width, 0],]
    voronoiTreemap(rootNode);

    _self.gspace = svg.append("g")
        .attr("transform", `translate(${coord[0]-_self.radius}, ${coord[1]-_self.radius})`);

    _self.vrPathG =  _self.gspace.selectAll("g.voroniG")
        .data(rootNode.leaves())
    .join("g")
        .attr("class", "voroniG")
        .style("cursor", "pointer")
        .on("mouseenter", function(){
            d3.select(this)
            .select("path")
            .style("stroke", "orange")
            .style("stroke-width", 5);
            d3.select(this).raise();
        })
        .on("mouseleave", function(){
            d3.select(this)
            .select("path")
            .style("stroke", "white")
            .style("stroke-width", .5);
        })
        .on("click", function(event, d){
            if(_self.context.vis == "us"){
                _self.context.text_reader.updatePosts(_self.context.text_data[d["data"]["name"]], color_scale);
            }else if(_self.context.vis == "nl"){
                if (event.metaKey || event.ctrlKey) {
                    console.log("Command/Control + Click detected on data:", d);
                    _self.context.oo_view.updateEntities(d.data.name);
                    return
                }
                var filtered_relations = _self.context.filtered_relations.filter(fr=>(_self.context.graph_entities[fr.entity1_id]["entity"]==d["data"]["name"])||(_self.context.graph_entities[fr.entity2_id]["entity"]==d["data"]["name"]));
                /* Links */
                link_counts = {}
                filtered_relations.forEach(item=>{
                    var value = item['relation'] || "";
                    var key = value.trim().toLowerCase();
                    link_counts[key] = (link_counts[key] || 0) + 1;
                });
                const N = _self.param_n;
                const link_topN = Object.entries(link_counts)
                .sort((a, b) => b[1] - a[1])
                .slice(0, N)
                .reduce((result, [key, value]) => { 
                result[key] = value;
                return result;
                }, {});
                _self.us = new us(filtered_relations, link_topN, color_scale, _self.context.graph_entities, "us", _self.context.text_reader, _self.emptyCanvas);
            }
        })

    _self.vrPath = _self.vrPathG
    .append("path")
        .attr("class", "voroniPath")
        .style("stroke", "white")
        .style("stroke-width", .5)
        .attr('d', function (d) {
            return d3.line()(d.polygon) + 'z';
        })
        .style("fill", d => color(getSubstringAfterFirstSpace(d.data.name)))

    _self.vrText = _self.vrPathG
    .append("text")
        .attr("class", "voroniText")
        .attr("text-anchor", "middle")
        .attr("dominant-baseline", "central")
        .attr("transform", function(d){
            var delta = d.data.name.split(/\s+/).length*10/2;
            return "translate("+[d.polygon.site.x/2, d.polygon.site.y-delta]+")";
        })
        .style("font-size", 10)
        .style("fill", d => getContrastColor(color(getSubstringAfterFirstSpace(d.data.name))))
        .style("text-anchor", "middle")
        .style("dominant-baseline", "middle")
        .attr("pointer-events", "none")
        .selectAll("tspan")
        .data(d=>{return d.data.name.split(/\s+/).map(e=>{return {'x': d.polygon.site.x/2, 'text': e}})}) 
    .join("tspan")
        .attr("x", d => d.x)
        .attr("dy", 10)
        .text(d=>d.text);
        
}


vr.prototype.computeCirclePath = function() {
    var _self = this;
    var points = 60,
        increment = 2*Math.PI/points,
        circlingPolygon = [];
    
    for (var a=0, i=0; i<points; i++, a+=increment) {
      circlingPolygon.push(
        [_self.radius + _self.radius*Math.cos(a), _self.radius + _self.radius*Math.sin(a)]
      )
    }
    
    return circlingPolygon;
}

vr.prototype.updatePath = function(x, y){
    var _self = this;
    _self.gspace
        .attr("transform", `translate(${x-_self.radius}, ${y-_self.radius})`);
}

vr.prototype.animateSelectedEntities = function(entities){
    var _self = this;
    _self.vrPath
        .filter(function(path){return entities.map(e=>e.name).indexOf(path.data.name)>=0})
        .each(function(path, path_index){
            const pathElement = d3.select(this);
            
            pathElement
                .transition()
                .duration(1000)
                .style("stroke-width", 10)
                .style("stroke", "white")
                .transition()
                .duration(1000)
                .style("stroke", "white")
                .style("stroke-width", 0.5);
        })
}