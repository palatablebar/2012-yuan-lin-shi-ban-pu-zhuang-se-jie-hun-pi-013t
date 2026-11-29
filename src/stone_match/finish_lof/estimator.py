def train_core(x, y):
    from sklearn.neighbors import LocalOutlierFactor
    return LocalOutlierFactor(n_neighbors=16, novelty=True, contamination='auto').fit(x[:, :6])

def model_value(model, x, ref):
    return -model.score_samples(x[:, :6])[0]
