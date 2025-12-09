function etcb(graph_entities, cb_container_id, color_scale, vis){
    var _self = this;
    _self.vis = vis;
    _self.color_scale = color_scale;
    var counts = {};
    graph_entities.forEach(item=>{
        var value = item['entity'] || "";
        var key = getSubstringAfterFirstSpace(value).trim().toLowerCase();
        counts[key] = (counts[key] || {"count": 0})
        counts[key]['count'] += 1;
    });
    const N = Math.floor(Object.keys(counts).length);
    _self.param_n = N;
    const topN = Object.entries(counts)
    .sort((a, b) => b[1]["count"] - a[1]["count"])
    .slice(0, N)
    .reduce((result, [key, value]) => { 
    result[key] = value; 
    return result; 
    }, {});
    _self.allData = Object.keys(topN).sort((a,b)=>topN[b]["count"] - topN[a]["count"]);
    _self.topN = topN;
    _self.setCheckBoxes(cb_container_id);
}

etcb.prototype.setCheckBoxes = function(cb_container_id){
    var _self = this;
    const N = 3;
    const $checkboxContainer = $(`#${cb_container_id}`);
    const $searchBox = $("<input type='text' class='etcb-serach-box' id='etcb-search-box' placeholder='Search Entities'>");
    const $selectAll = $("<input type='checkbox' class='etcb-select-all-checkbox' id='select-all'>");
    const $selectAllLabel = $("<label for='select-all'>Select/Unselect All</label>");
    $checkboxContainer.append($searchBox, $selectAll, $selectAllLabel, $("<br>"));

    let checkboxTimer;
    const doneClickingInterval = 1000;
    let latestCheckboxTimer;

    $selectAll.change(function() {
        clearTimeout(checkboxTimer);
        checkboxTimer = setTimeout(()=>{
            if(latestCheckboxTimer == checkboxTimer){
                $(".etcb-checkbox").prop("checked", $(this).prop("checked"));
                _self.filterData();
            }else{
                console.log(`latestCheckboxTimer: ${latestCheckboxTimer}; checkboxTimer: ${checkboxTimer}`)
            }
        }, doneClickingInterval);
        latestCheckboxTimer = checkboxTimer;
    });
      
    var categories = Object.keys(_self.topN);// .sort((a,b)=>_self.topN[b]["count"] - _self.topN[a]["count"]);
    var defaultOpt = ["gene", "protein", "disease"].filter(x=>categories.includes(x));
    categories = categories.filter(x=>!defaultOpt.includes(x)).sort((a,b)=>_self.topN[b]["count"] - _self.topN[a]["count"]);
    if(defaultOpt.length>0){
        categories = [...defaultOpt, ...categories].slice(0, -defaultOpt.length);
    }
    categories.forEach((category, i) => {
        var checked = (i < N)? "checked":"";
        var $cbContainerDiv = $("<div class='etcb-checkbox-container-div'></div>")
        const $checkbox = $("<input type='checkbox' class='etcb-checkbox' id='" + category.toLowerCase().replace(" ", "-") + "-checkbox' value='" + category + "' relation_id='" + _self.topN[category]["relation_id"] +  "' count='" + _self.topN[category]["count"] +  "'" + checked + ">");
        const $label = $("<label for='" + $checkbox.attr("id") + "'>" + category + "</label>");
        $checkboxContainer.append($cbContainerDiv);
        $cbContainerDiv.append($checkbox, $label, $("<br>"));
        $checkbox.change(()=>{
            clearTimeout(checkboxTimer);
            checkboxTimer = setTimeout(()=>{
                if(latestCheckboxTimer == checkboxTimer){
                    _self.filterData()
                }else{
                    console.log(`latestCheckboxTimer: ${latestCheckboxTimer}; checkboxTimer: ${checkboxTimer}`)
                }
            }, doneClickingInterval);
            latestCheckboxTimer = checkboxTimer;
        });
    });

    let typingTimer;
    const doneTypingInterval = 1000;
    let latestTypingTimer;

    $("#etcb-search-box").on("input", function() {
        let searchTerm = $(this).val().trim().toLowerCase();
        clearTimeout(typingTimer);
        typingTimer = setTimeout(()=>{
            if(latestTypingTimer==typingTimer){
                if (searchTerm == ""){
                    $("div.etcb-checkbox-container-div").show();
                }else{
                    $(".etcb-checkbox").each(function() {
                        let checkboxLabel = $(this).next("label").text().toLowerCase();
                        if (checkboxLabel.includes(searchTerm)) {
                        $(this).parent().show();
                        } else {
                        $(this).parent().hide();
                        }
                    });
                }
            }
        }, doneTypingInterval)
        latestTypingTimer = typingTimer;
    });

    _self.filterData();
}

etcb.prototype.filterData = function(){
    var _self = this;
    const checkedCategories = $(".etcb-checkbox:checked").map(function() {
        return $(this).val();
    }).get();
    console.log(checkedCategories);
    _self.vis.updateEntitiesAndRelations({'entity': checkedCategories});
}