<?php
function make_adder($x) {
    return fn($y) => $x + $y;
}
