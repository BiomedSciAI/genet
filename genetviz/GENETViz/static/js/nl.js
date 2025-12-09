function nl(graph, graph_entities, graph_relations, color_scale, text_reader, emptyCanvas, oo_view){
    var _self = this;
    _self.graph = graph;
    _self.animDuration = 1000;
    _self.radius = 40;
    _self.graph_entities = graph_entities;
    _self.graph_relations = graph_relations;
    _self.text_reader = text_reader;
    _self.emptyCanvas = emptyCanvas;
    _self.oo_view = oo_view;
    _self.filteredRelations = graph_relations.slice();
    _self.filteredRelationIds = graph_relations.map(d=>d['relation_id']);
    _self.constantFilteredRelationIds = _self.filteredRelationIds.slice();
    _self.currValue = _self.graph.links.map(item=>item.value);
    _self.vr = undefined;
    
    var counts = {};
    graph_entities.forEach(item=>{
        var value = item['entity'] || "";
        var key = getSubstringAfterFirstSpace(value).trim().toLowerCase();
        counts[key] = (counts[key] || {"count": 0})
        counts[key]['count'] += 1;
    });
    _self.param_entities_total = Object.keys(counts).length;
    _self.param_n = 30;
    _self.color_scale = color_scale;
    
    const margin = {top: 100, bottom:50, left: 50, right: 50};

    var windowWidth = window.innerWidth || document.documentElement.clientWidth || document.body.clientWidth;
    windowWidth = windowWidth*.6;

    var windowHeight = window.innerHeight || document.documentElement.clientHeight || document.body.clientHeight;
    windowHeight = windowHeight *.65;

    const width = windowWidth - margin.left - margin.right;
    const height = windowHeight - margin.top - margin.bottom;

    _self.linescale = d3.scaleLinear()
        .domain(d3.extent(graph.links, d=>d.value))
        .range([3, 20]);

    var svg = d3.select("#nl")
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
            _self.resetVoroni();
            emptyCanvas();
            resetPopup();
        })
    
    _self.links = svg
        .append("g")
            .selectAll("line")
            .data(graph.links)
        .join("path")
            .style("stroke", "lightgrey")
            .style("stroke-width", d=>_self.linescale(d.value))
            .style("fill", "none")
            .style("cursor", "pointer")
            .on("mouseenter", (event, d)=>{
                var filtered_relations = d['relation_ids'].map(e=>graph_relations[parseInt(e)]).filter(e=>e!=undefined&&_self.filteredRelationIds.includes(parseInt(e["relation_id"])));
                counts = {}
                filtered_relations.forEach(item=>{
                    var value = item['relation'] || "";
                    var key = value.trim().toLowerCase();
                    counts[key] = (counts[key] || 0) + 1;
                });

                const N = _self.param_n;
                const topN = Object.entries(counts)
                .sort((a, b) => b[1] - a[1])
                .slice(0, N)
                .reduce((result, [key, value]) => { 
                result[key] = value; 
                return result; 
                }, {});

                popup(topN, [event.pageX, event.pageY], "#D3D3D3")
                
            })
            .on("mouseleave", d=>{
                d3.selectAll("div.tooltip").remove();
            })
            .on("click", (event, d)=>{
                var filtered_relations = d['relation_ids'].map(e=>graph_relations[parseInt(e)]).filter(e=>e!=undefined&&_self.filteredRelationIds.includes(parseInt(e["relation_id"])));

                counts = {}
                filtered_relations.forEach(item=>{
                    var value = item['relation'] || "";
                    var key = value.trim().toLowerCase();
                    counts[key] = (counts[key] || 0) + 1;
                });

                const N = _self.param_n;
                const topN = Object.entries(counts)
                .sort((a, b) => b[1] - a[1])
                .slice(0, N)
                .reduce((result, [key, value]) => { 
                result[key] = value; 
                return result; 
                }, {});

                _self.us = new us(filtered_relations, topN, _self.color_scale, _self.graph_entities, "us", _self.text_reader, _self.emptyCanvas);
            })

    _self.nodes = svg
        .append("g")
            .selectAll("g.nodes")
            .data(graph.nodes)
        .join("g")
            .attr("class", "nodes")
            .style("cursor", "pointer")
            .on("mouseenter", (event, d)=>{
                var filtered_relations = graph_relations.filter(gr=>(d.entity_ids.indexOf(gr['entity1_id'])>=0)||(d.entity_ids.indexOf(gr['entity2_id'])>=0));

                counts = {}
                filtered_relations.forEach(item=>{
                    if(d['entity_cluster_id'] == item['entity1_cluster_id']){
                        key = item['entity1_id'];
                        counts[key] = (counts[key] || 0) + 1;
                    }
                    if(d['entity_cluster_id'] == item['entity2_cluster_id']){
                        key = item['entity2_id'];
                        counts[key] = (counts[key] || 0) + 1;
                    }
                });

                const N = _self.param_n;
                const topN = Object.entries(counts)
                .sort((a, b) => b[1] - a[1])
                .slice(0, N)
                .reduce((result, [key, value]) => { 
                result[graph_entities[key]['entity']] = value; 
                return result; 
                }, {});

                popup(topN, [event.pageX, event.pageY], "#D3D3D3", _self.color_scale)
            })
            .on("mouseleave", d=>{
                d3.selectAll("div.tooltip").remove();
            })
            .on("click", function(event, d){
                var index = graph.nodes.indexOf(d);
                var pn = this.parentNode;

                var filtered_relations = graph_relations.filter(gr=>(d.entity_ids.indexOf(gr['entity1_id'])>=0)||(d.entity_ids.indexOf(gr['entity2_id'])>=0));
                _self.highlightEdges([d['entity_cluster_id']]);

                counts = {}
                filtered_relations.forEach(item=>{
                    if(d['entity_cluster_id'] == item['entity1_cluster_id']){
                        key = item['entity1_id'];
                    }else if(d['entity_cluster_id'] == item['entity2_cluster_id']){
                        key = item['entity2_id'];
                    }
                    counts[key] = (counts[key] || 0) + 1;
                });

                const N = _self.param_n;
                const topN = Object.entries(counts)
                .sort((a, b) => b[1] - a[1])
                .slice(0, N)
                .reduce((result, [key, value]) => { 
                result[graph_entities[key]['entity']] = value; 
                return result; 
                }, {});

                _self.vr = {}
                _self.vr[index] = new vr(pn, topN, [d.x, d.y], _self.color_scale, {'vis': 'nl',  'filtered_relations': filtered_relations, 'graph_entities': _self.graph_entities, 'text_reader': _self.text_reader, 'oo_view': _self.oo_view}, _self.emptyCanvas);
            })
            
    _self.nodes_circ = _self.nodes.append("circle")
            .style("fill", "#00008b")
            .attr("r", _self.radius);

    _self.labels = _self.nodes
            .selectAll("text")
            .data(function(d){
                var index = graph.nodes.indexOf(d);
                var pn = this.parentNode;

                var filtered_relations = graph_relations.filter(gr=>(d.entity_ids.indexOf(gr['entity1_id'])>=0)||(d.entity_ids.indexOf(gr['entity2_id'])>=0));

                counts = {}
                filtered_relations.forEach(item=>{
                    if(d['entity_cluster_id'] == item['entity1_cluster_id']){
                        key = item['entity1_id'];
                    }else if(d['entity_cluster_id'] == item['entity2_cluster_id']){
                        key = item['entity2_id'];
                    }
                    counts[key] = (counts[key] || 0) + 1;
                });

                const N = _self.param_n;
                const topN = Object.entries(counts)
                .sort((a, b) => b[1] - a[1])
                .slice(0, N)
                .reduce((result, [key, value]) => { 
                result[graph_entities[key]['entity']] = value; 
                return result; 
                }, {});

                const selectedEntities = selectRepresentativeEntities(topN);
                return selectedEntities;

            })
        .join("text")
            .style("dominant-baseline", "hanging")
            .style("text-anchor", "middle")
            .style("font-size", "70%")
            .style("fill", getContrastColor('#00008b'))
            .attr("dy", (d,i)=> i*10 - d['size']*10/2)
            .text(d=>getSubstringBeforeFirstSpace(d['entity']));
    
    var simulation = d3
        .forceSimulation(graph.nodes)
        .force(
            "spring",
            d3
            .forceLink(graph.links)
            .strength(0.001)
            .distance(500)
        )
        .force("repel", d3.forceManyBody().strength(-250))
        .force("gravityX", d3.forceX(width / 2).strength(0.05))
        .force("gravityY", d3.forceY(height / 2).strength(0.05))
        .force("center", d3.forceCenter(width / 2, height / 2));

    function update() {
        _self.nodes
            .attr("transform", v=>`translate(${v.x},${v.y})`);  
        _self.links
            .attr("d", drawPath);
        if(_self.vr!=undefined){
            var index = Object.keys(_self.vr)[0];
            var x = graph.nodes[index]["x"];
            var y = graph.nodes[index]["y"];
            _self.vr[index].updatePath(x, y);
        }
    }

    simulation.on("tick", update);

    _self.nodes.call(drag(simulation));

    function drag(simulation){

        function dragstarted(event) {
            if (!event.active) simulation.alphaTarget(0.3).restart();
            event.subject.fx = event.subject.x;
            event.subject.fy = event.subject.y;
        }
        
        function dragged(event) {
            event.subject.fx = event.x;
            event.subject.fy = event.y;
        }
        
        function dragended(event) {
            if (!event.active) simulation.alphaTarget(0);
            event.subject.fx = null;
            event.subject.fy = null;
        }
        
        return d3.drag()
            .on("start", dragstarted)
            .on("drag", dragged)
            .on("end", dragended);
    }

    function drawPath(d){
        var x1 = d.source.x,
            y1 = d.source.y,
            x2 = d.target.x,
            y2 = d.target.y,
            dx = x2 - x1,
            dy = y2 - y1,
            dr = Math.sqrt(dx * dx + dy * dy),
        
            drx = dr,
            dry = dr,
            xRotation = 0,
            largeArc = 0,
            sweep = 1;
        
            if ( x1 === x2 && y1 === y2 ) {
                xRotation = -45;
                largeArc = 1;
                drx = 50;
                dry = 50;            
                x2 = x2 + 1;
                y2 = y2 + 1;
            } 
        
        return "M" + x1 + "," + y1 + "A" + drx + "," + dry + " " + xRotation + "," + largeArc + "," + sweep + " " + x2 + "," + y2;
    }
}

nl.prototype.updateEntitiesAndRelations = function(obj){
    var _self = this;
    for (const [key, value] of Object.entries(obj)) {
        if(key == 'entity'){
            _self.filteredNodeTypes = value;
        }else if(key == 'relation'){
            _self.filteredRelationIds = value.flat();
        }
        var fri = []
        _self.constantFilteredRelationIds.forEach(function(rid){
            var gr = _self.graph_relations[rid];
            if((_self.filteredNodeTypes.indexOf(getSubstringAfterFirstSpace(_self.graph_entities[gr['entity2_id']]["entity"]))>=0)){
                fri.push(rid);
            }
        })
        if(_self.filteredRelationIds.length > 0){
            _self.filteredRelationIds = getIntersection(_self.filteredRelationIds, fri);
        }else{
            _self.filteredRelationIds = [];
        }
        _self.filteredRelations = _self.graph_relations.filter(gr=>_self.filteredRelationIds.indexOf(gr['relation_id'])>=0);
    }
    _self.adjustNodeWeight();
    _self.adjustEdgeWeight();
    _self.adjustLabels();
}

nl.prototype.adjustLabels = function(){
    var _self = this;
    _self.labels = _self.nodes
            .selectAll("text")
            .data(function(d){
                var filtered_relations = _self.filteredRelations.filter(gr=>(d.entity_ids.indexOf(gr['entity1_id'])>=0)||(d.entity_ids.indexOf(gr['entity2_id'])>=0 && _self.filteredNodeTypes.indexOf(getSubstringAfterFirstSpace(_self.graph_entities[gr['entity2_id']]["entity"]))>=0));

                counts = {}
                filtered_relations.forEach(item=>{
                    if(d['entity_cluster_id'] == item['entity1_cluster_id']){
                        key = item['entity1_id'];
                        counts[key] = (counts[key] || 0) + 1;
                    }
                    if(d['entity_cluster_id'] == item['entity2_cluster_id']){
                        key = item['entity2_id'];
                        counts[key] = (counts[key] || 0) + 1;
                    }
                });
        
                const N = _self.param_n;
                const topN = Object.entries(counts)
                .sort((a, b) => b[1] - a[1])
                .slice(0, N)
                .reduce((result, [key, value]) => { 
                result[_self.graph_entities[key]['entity']] = value; 
                return result; 
                }, {});        

                const selectedEntities = selectRepresentativeEntities(topN);
                return selectedEntities;

            })
        .join("text")
            .style("dominant-baseline", "hanging")
            .style("text-anchor", "middle")
            .style("font-size", "70%")
            .style("fill", getContrastColor('#00008b'))
            .attr("dy", (d,i)=> i*10 - d['size']*10/2)
            .text(d=>getSubstringBeforeFirstSpace(d['entity']))
}

nl.prototype.adjustEdgeWeight = function(){
    var _self = this;
    _self.prevValue = Object.assign([], _self.currValue);
    _self.currValue = _self.graph.links.map(item=>item['relation_ids'].filter(rid=>_self.filteredRelationIds.includes(rid)).length);

    _self.links
        .transition()
        .duration(_self.animDuration)
        .style("stroke", (d,i)=>{
            var percentChange = (_self.currValue[i]-_self.prevValue[i])/_self.prevValue[i]*100;
            if(percentChange > 50){
                return "red"
            }else if(percentChange < -50){
                return "blue"
            }else{
                return "lightgrey"
            }
        })
        .style("stroke-width", (d,i)=>{
            return _self.linescale(_self.currValue[i]);
        })
        .transition()
        .delay(10000)
        .style("stroke", "lightgrey");

    _self.links.on("mouseenter", (event, d)=>{
            var filtered_relations = d['relation_ids'].map(e=>_self.graph_relations[parseInt(e)]).filter(e=>e!=undefined&&_self.filteredRelationIds.includes(parseInt(e["relation_id"]))&&(_self.filteredNodeTypes.indexOf(getSubstringAfterFirstSpace(_self.graph_entities[e['entity2_id']]["entity"]))>=0));

            counts = {}
            filtered_relations.forEach(item=>{
                var value = item['relation'] || "";
                var key = value.trim().toLowerCase();
                counts[key] = (counts[key] || 0) + 1;
            });

            const N = _self.param_n;
            const topN = Object.entries(counts)
            .sort((a, b) => b[1] - a[1])
            .slice(0, N)
            .reduce((result, [key, value]) => { 
            result[key] = value;
            return result;
            }, {});

            popup(topN, [event.pageX, event.pageY], "#D3D3D3")
            
        })
        .on("mouseleave", d=>{
            d3.selectAll("div.tooltip").remove();
        })
        .on("click", (event, d)=>{
            var filtered_relations = d['relation_ids'].map(e=>_self.graph_relations[parseInt(e)]).filter(e=>e!=undefined&&_self.filteredRelationIds.includes(parseInt(e["relation_id"]))&&(_self.filteredNodeTypes.indexOf(getSubstringAfterFirstSpace(_self.graph_entities[e['entity2_id']]["entity"]))>=0));
             _self.highlightEdges([d["source"]['entity_cluster_id'], d["target"]['entity_cluster_id']]);

            counts = {}
            filtered_relations.forEach(item=>{
                var value = item['relation'] || "";
                var key = value.trim().toLowerCase();
                counts[key] = (counts[key] || 0) + 1;
            });

            const N = _self.param_n;
            const topN = Object.entries(counts)
            .sort((a, b) => b[1] - a[1])
            .slice(0, N)
            .reduce((result, [key, value]) => { 
            result[key] = value;
            return result;
            }, {});

            _self.us = new us(filtered_relations, topN, _self.color_scale, _self.graph_entities, "us", _self.text_reader, _self.emptyCanvas);
        })
}

nl.prototype.adjustNodeWeight = function(){
    var _self = this;
    _self.nodes
    .on("mouseenter", (event, d)=>{
        var filtered_relations = _self.filteredRelations.filter(gr=>(d.entity_ids.indexOf(gr['entity1_id'])>=0)||(d.entity_ids.indexOf(gr['entity2_id'])>=0 && _self.filteredNodeTypes.indexOf(getSubstringAfterFirstSpace(_self.graph_entities[gr['entity2_id']]["entity"]))>=0));

        counts = {}
        filtered_relations.forEach(item=>{
            if(d['entity_cluster_id'] == item['entity1_cluster_id']){
                key = item['entity1_id'];
                counts[key] = (counts[key] || 0) + 1;
            }
            if(d['entity_cluster_id'] == item['entity2_cluster_id']){
                key = item['entity2_id'];
                counts[key] = (counts[key] || 0) + 1;
            }
        });

        const N = _self.param_n;
        const topN = Object.entries(counts)
        .sort((a, b) => b[1] - a[1])
        .slice(0, N)
        .reduce((result, [key, value]) => { 
        result[_self.graph_entities[key]['entity']] = value; 
        return result; 
        }, {});

        popup(topN, [event.pageX, event.pageY], "#D3D3D3", _self.color_scale)
    })
    .on("mouseleave", d=>{
        d3.selectAll("div.tooltip").remove();
    })
    .on("click", function(event, d){
        var index = _self.graph.nodes.indexOf(d);
        var pn = this.parentNode;
        var filtered_relations = _self.filteredRelations.filter(gr=>(d.entity_ids.indexOf(gr['entity1_id'])>=0)||(d.entity_ids.indexOf(gr['entity2_id'])>=0 && _self.filteredNodeTypes.indexOf(getSubstringAfterFirstSpace(_self.graph_entities[gr['entity2_id']]["entity"]))>=0));
        _self.highlightEdges([d['entity_cluster_id']]);
        counts = {}
        filtered_relations.forEach(item=>{
            if(d['entity_cluster_id'] == item['entity1_cluster_id']){
                key = item['entity1_id'];
                counts[key] = (counts[key] || 0) + 1;
            }
            if(d['entity_cluster_id'] == item['entity2_cluster_id']){
                key = item['entity2_id'];
                counts[key] = (counts[key] || 0) + 1;
            }
        });

        const N = _self.param_n;
        const topN = Object.entries(counts)
        .sort((a, b) => b[1] - a[1])
        .slice(0, N)
        .reduce((result, [key, value]) => { 
        result[_self.graph_entities[key]['entity']] = value; 
        return result; 
        }, {});

        _self.vr = {}
        _self.vr[index] = new vr(pn, topN, [d.x, d.y], _self.color_scale, {'vis': 'nl',  'filtered_relations': filtered_relations, 'graph_entities': _self.graph_entities, 'text_reader': _self.text_reader, 'oo_view': _self.oo_view}, _self.emptyCanvas);
    })
}

nl.prototype.highlightEntities = function(entities){
    var _self = this;
    _self.resetVoroni();
    _self.vr = {};
    _self.nodes
    .filter(function(node,node_index){return entities.map(e=>e.entity_cluster_id).indexOf(node_index)>=0})
    .each(function(d, node_index){
        var index = _self.graph.nodes.indexOf(d);
        var pn = this.parentNode;
        var filtered_relations = _self.filteredRelations.filter(gr=>(d.entity_ids.indexOf(gr['entity1_id'])>=0)||(d.entity_ids.indexOf(gr['entity2_id'])>=0 && _self.filteredNodeTypes.indexOf(getSubstringAfterFirstSpace(_self.graph_entities[gr['entity2_id']]["entity"]))>=0));

        counts = {}
        filtered_relations.forEach(item=>{
            if(d['entity_cluster_id'] == item['entity1_cluster_id']){
                key = item['entity1_id'];
                counts[key] = (counts[key] || 0) + 1;
            }
            if(d['entity_cluster_id'] == item['entity2_cluster_id']){
                key = item['entity2_id'];
                counts[key] = (counts[key] || 0) + 1;
            }
        });

        const N = _self.param_n;
        const topN = Object.entries(counts)
        .sort((a, b) => b[1] - a[1])
        .slice(0, N)
        .reduce((result, [key, value]) => { 
        result[_self.graph_entities[key]['entity']] = value; 
        return result; 
        }, {});

        _self.vr[index] = new vr(pn, topN, [d.x, d.y], _self.color_scale, {'vis': 'nl',  'filtered_relations': filtered_relations, 'graph_entities': _self.graph_entities, 'text_reader': _self.text_reader, 'oo_view': _self.oo_view}, _self.emptyCanvas);
        _self.vr[index].animateSelectedEntities(entities);
    })
}

nl.prototype.resetVoroni = function(){
    var _self = this;
    d3.selectAll(".voroniG").remove();
    d3.selectAll(".voroniPath").remove();
    d3.selectAll(".voroniText").remove();
    _self.vr = undefined;
    _self.highlightEdges([])
}

nl.prototype.highlightEdges = function(entity_cluster_ids){
    var _self = this;
    var coeff = 0;
    if (entity_cluster_ids.length >= 2){
         _self.links
            .filter(d=>(d["source"]['entity_cluster_id']!=entity_cluster_ids[0]) || (d["target"]['entity_cluster_id']!=entity_cluster_ids[1]))
            .style("stroke-dasharray", null)
            .style("stroke", "lightgrey")
            .style("stroke-width", (d,i)=>{
                return _self.linescale(_self.currValue[i]);
            });

        _self.links
            .filter(d=>(d["source"]['entity_cluster_id']==entity_cluster_ids[0]) && (d["target"]['entity_cluster_id']==entity_cluster_ids[1]))
            .style("stroke-dasharray", "5 5")
            .style("stroke", "#0f62fe")
            .style("stroke-width", (d,i)=>{
                return _self.linescale(_self.currValue[i])*2.5;
            })
            .raise();
        
        coeff=1;
    }else if(entity_cluster_ids.length == 1){
        _self.links
            .filter(d=>(entity_cluster_ids.indexOf(d["source"]['entity_cluster_id'])<0) && (entity_cluster_ids.indexOf(d["target"]["entity_cluster_id"])<0))
            .style("stroke-dasharray", null)
            .style("stroke", "lightgrey")
            .style("stroke-width", (d,i)=>{
                return _self.linescale(_self.currValue[i]);
            });

        _self.links
            .filter(d=>(entity_cluster_ids.indexOf(d["source"]['entity_cluster_id'])>=0) || (entity_cluster_ids.indexOf(d["target"]['entity_cluster_id'])>=0))
            .style("stroke-dasharray", "5 5")
            .style("stroke", "#0f62fe")
            .style("stroke-width", (d,i)=>{
                return _self.linescale(_self.currValue[i])*2.5;
            })
            .raise();
        coeff=3;
    }else{
         _self.links
            .style("stroke-dasharray", null)
            .style("stroke", "lightgrey")
            .style("stroke-width", (d,i)=>{
                return _self.linescale(_self.currValue[i]);
            });
    }

    _self.nodes_circ
        .attr("r", d=>(entity_cluster_ids.indexOf(d["entity_cluster_id"])>=0)? _self.radius*coeff: _self.radius)
        .style("stroke",  d=>(entity_cluster_ids.indexOf(d["entity_cluster_id"])>=0)? "#0f62fe": null)
        .style("stroke-width", d=>(entity_cluster_ids.indexOf(d["entity_cluster_id"])>=0)? 10: null);

}