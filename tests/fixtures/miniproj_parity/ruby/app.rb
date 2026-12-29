def load()
    return clean()
end

def clean()
    return ["a", "b"]
end

def summarize()
    return clean().length
end

def compute_alpha()
    return clean().length + 1
end

def compute_beta()
    return clean().length + 2
end

def island()
    return 7
end

def main()
    load()
    summarize()
    does_not_exist()
end
