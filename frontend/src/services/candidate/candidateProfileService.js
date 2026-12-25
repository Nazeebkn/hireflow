import api from "../api";

const profileRequests = new Map();

export const createCandidateProfile = async (formData) => {
  const response = await api.post(
    "/candidate/profile/",
    formData,
    {
      headers: {
        "Content-Type": "multipart/form-data",
      },
    }
  );

  return response.data;
};

export const updateCandidateProfile = async (formData) => {
  const response = await api.put(
    "/candidate/profile/",
    formData,
    {
      headers: {
        "Content-Type": "multipart/form-data",
      },
    }
  );

  return response.data;
};


export const getCandidateProfile = () => {
  const accessToken =
    localStorage.getItem("accessToken") ||
    sessionStorage.getItem("accessToken");

  if (!accessToken) {
    return api
      .get("/candidate/profile/")
      .then((response) => response.data);
  }

  const existingRequest = profileRequests.get(accessToken);

  if (existingRequest) {
    return existingRequest;
  }

  let request;
  request = api
    .get("/candidate/profile/")
    .then((response) => response.data)
    .finally(() => {
      if (profileRequests.get(accessToken) === request) {
        profileRequests.delete(accessToken);
      }
    });

  profileRequests.set(accessToken, request);
  return request;
};


export const completeCandidateProfile = async (data) => {
  const response = await api.patch(
    "/candidate/profile/completion/",
    data
  );

  return response.data;
};