import importlib

def import_class(class_path):
    if type(class_path) is str:
        split_path = class_path.rsplit(".", 1)
        module_name, class_name = split_path[0], split_path[1]
        return getattr(importlib.import_module(module_name), class_name)
    else:
        return class_path