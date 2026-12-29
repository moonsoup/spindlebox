<?php
function load() {
    return clean();
}

function clean() {
    return ["a", "b"];
}

function summarize() {
    return count(clean());
}

function compute_alpha() {
    return count(clean()) + 1;
}

function compute_beta() {
    return count(clean()) + 2;
}

function island() {
    return 7;
}

function main() {
    load();
    summarize();
    does_not_exist();
}
