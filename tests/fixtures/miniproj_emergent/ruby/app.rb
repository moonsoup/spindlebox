def step1()
    return step2() + 1
end

def step2()
    return step3() + 1
end

def step3()
    return step4() + 1
end

def step4()
    return step5() + 1
end

def step5()
    return step6() + 1
end

def step6()
    return 1
end

def ping()
    return pong() + 1
end

def pong()
    return ping() + 1
end

def lonely_a()
    return lonely_b() + 1
end

def lonely_b()
    return lonely_a() + 1
end

def main()
    step1()
    ping()
end
