function main(graph, graph_entities, graph_relations, llm_service){
    console.log(graph);
    console.log(graph_entities);
    console.log(graph_relations);
    var color_scale = generateD3ColorScaleFromArrayOfObjects(graph_entities, 'entity');
    var mytr = new tr(graph_entities, graph_relations, color_scale, 'text_container', llm_service);
    var ra_outcome = rankAttributes(graph_relations, graph_entities);
    console.log(ra_outcome);
    var myoo = new oo(graph_entities, graph_relations, color_scale, mytr);
    var mynl = new nl(graph, graph_entities, graph_relations, color_scale, mytr, emptyCanvas, myoo);
    var myetcb = new etcb(graph_entities, "etcb_container", color_scale, mynl);
    var myrtcb = new rtcb(graph_relations, "rtcb_container", mynl);
    var mybs = new bs(graph_entities, mynl);

    const checkbox = $('#enableProportionSliderCheckbox');
    const slider = $('#proportionSlider');
    const sliderValueLabel = $('#proportionSliderValueLabel');

    checkbox.on('change', function() {
        if (this.checked) {
            slider.prop('disabled', false);
            sliderValueLabel.show();
            sliderValueLabel.text(`Top ${slider.val()}%`);
        } else {
            slider.prop('disabled', true);
            sliderValueLabel.hide();
        }
    });

    slider.on('input', function() {
        updateValue(slider.val())
    });

    slider.on('mouseup touchend', function() {
        updateValue(slider.val())
        mynl.param_n = Math.floor(mynl.param_entities_total * parseInt(slider.val())/100);
    });

    function updateValue(value){
        sliderValueLabel.text(`Top ${slider.val()}%`);
    }

    if(!checkbox.prop('checked')) {
        sliderValueLabel.hide();
    }

    function emptyCanvas(){
        mybs.emptyBubblesArray();
        mynl.resetVoroni();
        myoo.emptyCanvas();
    }
    
}