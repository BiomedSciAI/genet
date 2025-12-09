function ps(pmc_ids, graph_relations, mynl){
    var _self = this;
    _self.pmc_ids = pmc_ids;
    _self.graph_relations = graph_relations;
    _self.mynl = mynl
    _self.bubbles = [];

    let pmcSearchTimer;
    let latestPmcSearchTimer;
    let doneSearchInterval=1000;

    $("#pmc-search-input").on("input", function() {
        clearTimeout(pmcSearchTimer);
        pmcSearchTimer = setTimeout(()=>{
            if(latestPmcSearchTimer == pmcSearchTimer){
                _self.updateSuggestions(String($(this).val()));
            }else{
                console.log(`latestPmcSearchTimer: ${latestPmcSearchTimer}; pmcSearchTimer: ${pmcSearchTimer}`);
            }
        }, doneSearchInterval)
        latestPmcSearchTimer = pmcSearchTimer;
    });
    
    $("#pmc-search-input").on("blur", function() {
        setTimeout(function() {
            $("#pmc-suggestions").hide();
        }, 1000);
    });
        
    $("#pmc-search-input").on("keypress", function(event) {
        if (event.which === 13) {
            if($("#pmc-suggestions").children().length > 0){
                $($("#pmc-suggestions").children()[0]).click();
            }
            else if($(this).val() !== ""){
                _self.createBubble(String( $(this).val()));
                $(this).val("");
            }
            $("#pmc-suggestions").hide();
        }
    });
}

ps.prototype.emptyBubblesArray = function(){
    var _self = this;
    _self.bubbles = [];
    $("#pmc-bubbles").children().remove();
}

ps.prototype.triggerSearch = function(currentBubbles){
    var _self = this;
    // _self.mynl.highlightEntities(currentBubbles);
    var relation_ids = _self.graph_relations.filter(gr=>{
        const doc_val = gr?.doc_id ?? gr?.doi;
        if(doc_val==null){
            return false
        }else{
            return currentBubbles.indexOf(doc_val)>=0
        }
    }).map(gr=>gr.relation_id);
    _self.mynl.updateEntitiesAndRelations({'relation': relation_ids});
}

ps.prototype.createBubble = function(entity){
    var _self = this;
    const bubble = $("<div>").addClass("pmc-bubble");
    bubble.text(entity);
    const closeButton = $("<span style='padding: 5px; cursor: pointer'>").addClass("close-button").html("&#x2716;");
    bubble.append(closeButton);
    $("#pmc-bubbles").append(bubble);
    _self.bubbles.push(entity);
    closeButton.click(function(){
        _self.bubbles = _self.bubbles.filter(b=>b!=entity);
        bubble.remove();
        _self.triggerSearch(_self.bubbles);
    });
    _self.triggerSearch(_self.bubbles);
}

ps.prototype.updateSuggestions = function(query){
    var _self = this;
    const filteredEntities = _self.pmc_ids.filter(entity =>
        String(entity).toLowerCase().includes(String(query).toLowerCase())
    );

    $("#pmc-suggestions").empty();
    if (query && filteredEntities.length > 0) {
        filteredEntities.forEach(entity => {
            const suggestion = $("<div>")
                .addClass("pmc-suggestion")
                .text(entity)
                .data("entity", entity)
                .click(function() {
                _self.createBubble($(this).data("entity"));
                $("#pmc-search-input").val("");
                $("#pmc-suggestions").hide();
                });
            $("#pmc-suggestions").append(suggestion);
        });
        $("#pmc-suggestions").show();
    } else {
        $("#pmc-suggestions").hide();
    }
}