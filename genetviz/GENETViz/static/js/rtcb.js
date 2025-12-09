function rtcb(graph_relations, cb_container_id, vis){
    var _self = this;
    _self.vis = vis;
    var counts = {};
    graph_relations.forEach(item=>{
        var value = item['relation'] || "";
        var key = value.trim().toLowerCase();
        counts[key] = (counts[key] || {"relation_id": [], "count": 0})
        counts[key]['count'] += 1;
        counts[key]['relation_id'].push(item['relation_id']);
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
    _self.filteredRelationIds = _self.allData.map(item=>topN[item]["relation_id"])
    _self.topN = topN;
    _self.setCheckBoxes(cb_container_id);
}

rtcb.prototype.setCheckBoxes = function(cb_container_id){
    var _self = this;
    const N = 20;
    const $checkboxContainer = $(`#${cb_container_id}`);
    const $searchBox = $("<input type='text' class='rtcb-serach-box' id='rtcb-search-box' placeholder='Search Relations'>")
    const $selectAll = $("<input type='checkbox' class='rtcb-select-all-checkbox' id='select-all'>");
    const $selectAllLabel = $("<label for='select-all'>Select/Unselect All</label>");
    $checkboxContainer.append($searchBox, $selectAll, $selectAllLabel, $("<br>"));

    let checkboxTimer;
    const doneClickingInterval = 1000;
    let latestCheckboxTimer;

    $selectAll.change(function() {
        clearTimeout(checkboxTimer);
        checkboxTimer = setTimeout(()=>{
            if(latestCheckboxTimer == checkboxTimer){
                $(".rtcb-checkbox").prop("checked", $(this).prop("checked"));
                _self.filterData();
            }else{
                console.log(`latestCheckboxTimer: ${latestCheckboxTimer}; checkboxTimer: ${checkboxTimer}`)
            }
        }, doneClickingInterval);
        latestCheckboxTimer = checkboxTimer;
    });

    var categories = Object.keys(_self.topN).sort((a,b)=>_self.topN[b]["count"] - _self.topN[a]["count"]);
    categories.forEach((category, i) => {
        var checked = (i < N)? "checked":"";
        var $cbContainerDiv = $("<div class='rtcb-checkbox-container-div'></div>")
        const $checkbox = $("<input type='checkbox' class='rtcb-checkbox' id='" + category.toLowerCase().replace(" ", "-") + "-checkbox' value='" + category + "' relation_id='" + _self.topN[category]["relation_id"] +  "' count='" + _self.topN[category]["count"] +  "'" + checked + ">");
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

    $("#rtcb-search-box").on("input", function() {
        let searchTerm = $(this).val().trim().toLowerCase();
        clearTimeout(typingTimer);
        typingTimer = setTimeout(()=>{
            if(latestTypingTimer==typingTimer){
                if (searchTerm == ""){
                    $("div.rtcb-checkbox-container-div").show();
                }else{
                    $(".rtcb-checkbox").each(function() {
                        let checkboxLabel = $(this).next("label").text().toLowerCase();
                        if (checkboxLabel.includes(searchTerm)) {
                        $(this).parent().show();
                        } else {
                        $(this).parent().hide();
                        }
                    });
                }
            }else{
                console.log(`latestTypingTimer: ${latestTypingTimer}; typingTimer: ${typingTimer}`)
            }
        }, doneTypingInterval)
        latestTypingTimer = typingTimer;
    });

    _self.filterData();
}

rtcb.prototype.filterData = function(){
    var _self = this;
    const checkedCategories = $(".rtcb-checkbox:checked").map(function() {
        return $(this).val();
    }).get();
    _self.filteredRelationIds = _self.allData.filter(item => checkedCategories.includes(item)).map(item=>_self.topN[item]["relation_id"]);
    _self.vis.updateEntitiesAndRelations({'relation': _self.filteredRelationIds});
}